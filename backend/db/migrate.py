"""The one-shot job that prepares the database. Safe to run on every start.

python -m db.migrate            bootstrap roles, run migrations, seed an empty database
python -m db.migrate --no-seed  the same without lab customers
"""

import argparse
import os
import sys
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config

from db import seed
from db.bootstrap import bootstrap

BACKEND = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    return config


def upgrade(revision: str = "head") -> None:
    command.upgrade(alembic_config(), revision)


def downgrade(revision: str) -> None:
    command.downgrade(alembic_config(), revision)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-seed", action="store_true")
    args = parser.parse_args()

    bootstrap()
    upgrade()
    if not args.no_seed:
        with psycopg.connect(os.environ["DATABASE_OWNER_URL"]) as conn:
            if seed.is_empty(conn):
                print(f"seeded {seed.load(conn)} customers")
            else:
                print("database already has customers, not seeding")
    print("migrate ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (psycopg.Error, RuntimeError) as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        sys.exit(1)
