"""Shared start-up for the three MCP servers (Step 5)."""

import inspect
import logging
import os
import sys
import time
from collections.abc import Callable
from functools import wraps

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.audit import session_ref
from app.observability import MCP_TOOL_CALLS, MCP_TOOL_SECONDS
from app.tracing import current_trace_id, extract_context, setup, tracer
from bank.store import BankError, audit_context
from db.pool import UNAVAILABLE, is_ready

log = logging.getLogger("mcp")

UNAVAILABLE_MESSAGE = "The bank system is temporarily unavailable. Please try again in a moment."
SERVER_NAME = os.environ.get("MCP_SERVER_NAME", "mcp")


def _request_meta(ctx: Context | None) -> dict:
    """The custom _meta keys the API sends with each tool call: session_id and traceparent."""
    meta = getattr(getattr(ctx, "request_context", None), "meta", None)
    if meta is None:
        return {}
    data = meta.model_dump() if hasattr(meta, "model_dump") else dict(meta)
    return {"session_id": session_ref(data.get("session_id")), "traceparent": data.get("traceparent")}


def bank_tool(function: Callable) -> Callable:
    """Wrap a tool so it knows who is calling and fails in a way the agent can read.

    - The trace the API started continues here as a child span, and its id goes into audit rows.
    - A bank refusal becomes a tool error the agent can read. MCP hides the message of any other
      exception, so the model only ever sees "Which account?" style text, not a stack trace.
    - A database outage becomes a short "try again" message, and the full error goes to the log.
    """

    @wraps(function)
    def wrapper(*args, ctx: Context | None = None, **kwargs):
        meta = _request_meta(ctx)
        started = time.perf_counter()
        outcome = "ok"
        with tracer().start_as_current_span(
            f"tool {function.__name__}", context=extract_context(meta.get("traceparent")), attributes={"mcp.server": SERVER_NAME}
        ):
            token = audit_context.set({"session_id": meta.get("session_id"), "trace_id": current_trace_id()})
            try:
                return function(*args, **kwargs)
            except BankError as error:
                outcome = "refused"
                raise ToolError(str(error)) from error
            except UNAVAILABLE as error:
                outcome = "unavailable"
                log.error("database unavailable in %s: %s", function.__name__, error)
                raise ToolError(UNAVAILABLE_MESSAGE) from error
            except Exception:
                outcome = "error"
                log.exception("tool %s failed", function.__name__)
                raise
            finally:
                audit_context.reset(token)
                MCP_TOOL_CALLS.labels(SERVER_NAME, function.__name__, outcome).inc()
                MCP_TOOL_SECONDS.labels(SERVER_NAME, function.__name__).observe(time.perf_counter() - started)

    # The Context parameter is injected by the MCP server and hidden from the model's tool schema.
    signature = inspect.signature(function)
    context_param = inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context, default=None)
    wrapper.__annotations__ = {**getattr(function, "__annotations__", {}), "ctx": Context}
    wrapper.__signature__ = signature.replace(parameters=[*signature.parameters.values(), context_param])  # type: ignore[attr-defined]
    return wrapper


def add_operational_routes(server: MCPServer) -> None:
    @server.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    @server.custom_route("/ready", methods=["GET"])
    async def ready(_: Request) -> Response:
        ok = is_ready("BANK_DATABASE_URL")
        return JSONResponse({"status": "ok" if ok else "database unavailable"}, status_code=200 if ok else 503)

    @server.custom_route("/metrics", methods=["GET"])
    async def metrics(_: Request) -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def run(server: MCPServer, default_port: int) -> None:
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout, format='{"level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}'
    )
    setup(f"mcp-{SERVER_NAME}")
    add_operational_routes(server)
    host = os.environ.get("MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("MCP_PORT", default_port))
    allowed_hosts = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    security = None
    if allowed_hosts:
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            allowed_origins=[],
        )
    server.run(
        "streamable-http",
        host=host,
        port=port,
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
