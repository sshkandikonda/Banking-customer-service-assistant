"""A sub-agent's connection to its MCP server (Step 5)."""

import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from mcp import Client

from app.tracing import inject_meta, tracer


class ToolServerUnavailable(Exception):
    """An MCP server could not be reached."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    data: dict


class McpToolClient:
    """Opens one MCP connection for one sub-agent run.

    `server` is a URL in the running system. Tests pass an in-process MCPServer instead.
    """

    def __init__(self, server, timeout_seconds: float):
        self._client = Client(server, read_timeout_seconds=timeout_seconds)

    async def __aenter__(self) -> "McpToolClient":
        try:
            await self._client.__aenter__()
        except Exception as error:
            raise ToolServerUnavailable("A bank tool server is not available.") from error
        return self

    async def __aexit__(self, *exc) -> None:
        await self._client.__aexit__(*exc)

    async def list_tools(self) -> list[ToolSpec]:
        try:
            listing = await self._client.list_tools()
        except Exception as error:
            raise ToolServerUnavailable("A bank tool server is not available.") from error
        return [ToolSpec(t.name, t.description or "", dict(t.input_schema)) for t in listing.tools]

    async def call_tool(self, name: str, arguments: dict, session_id: str = "") -> ToolOutcome:
        """Call a tool. The session id and the current trace travel in the request _meta."""
        with tracer().start_as_current_span(f"mcp call {name}", attributes={"mcp.tool": name}):
            meta = {**inject_meta(), **({"session_id": session_id} if session_id else {})}
            try:
                result = await self._client.call_tool(name, arguments, meta=meta)
            except Exception as error:
                raise ToolServerUnavailable("A bank tool server is not available.") from error
        text = "".join(getattr(block, "text", "") for block in result.content)
        if result.is_error:
            return ToolOutcome(False, {"error": text or "The tool failed."})
        structured = getattr(result, "structured_content", None)
        if isinstance(structured, dict):
            return ToolOutcome(True, structured)
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = {"text": text}
        return ToolOutcome(True, data if isinstance(data, dict) else {"result": data})


ToolClientFactory = Callable[[object], AbstractAsyncContextManager[McpToolClient]]
