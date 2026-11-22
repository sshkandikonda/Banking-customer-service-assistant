"""PostgreSQL connection pools.

Each service connects with its own database role (see db/bootstrap.py), so the
URL comes from an environment variable that differs per container:

    BANK_DATABASE_URL     the MCP servers (a different role in each container)
    SESSION_DATABASE_URL  the API (sessions and audit only, no bank tables)

A pool is opened without waiting, so a process can start while the database is
still down. The first query then fails with a short timeout, which the callers
turn into "service unavailable" instead of hanging.
"""

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

_lock = threading.Lock()
_pools: dict[str, ConnectionPool] = {}

# Errors that mean "the database cannot be used right now", as opposed to a bug or a refused request.
UNAVAILABLE = (psycopg.OperationalError, PoolTimeout)


def database_url(env_name: str) -> str:
    url = os.environ.get(env_name, "")
    if not url:
        raise RuntimeError(f"{env_name} is not set.")
    return url


def get_pool(env_name: str = "BANK_DATABASE_URL") -> ConnectionPool:
    url = database_url(env_name)
    with _lock:
        pool = _pools.get(url)
        if pool is None:
            pool = ConnectionPool(
                url,
                min_size=1,
                max_size=int(os.environ.get("DB_POOL_MAX", "10")),
                timeout=float(os.environ.get("DB_POOL_TIMEOUT", "5")),
                kwargs={"row_factory": dict_row, "connect_timeout": 5},
                open=False,
                name=f"pool-{env_name.lower()}",
            )
            pool.open(wait=False)
            _pools[url] = pool
        return pool


@contextmanager
def connection(env_name: str = "BANK_DATABASE_URL") -> Iterator[psycopg.Connection]:
    """A pooled connection. The transaction commits when the block ends and rolls back on an error."""
    with get_pool(env_name).connection() as conn:
        yield conn


def is_ready(env_name: str) -> bool:
    try:
        with connection(env_name) as conn:
            conn.execute("SELECT 1")
        return True
    except (*UNAVAILABLE, RuntimeError):
        return False


def close_pools() -> None:
    with _lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        pool.close()
