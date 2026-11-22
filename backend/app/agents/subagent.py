"""A domain sub-agent (Steps 2, 3, and 5).

Each sub-agent owns one MCP server and only sees the tools on it that the
authorisation table allows for this customer. It runs the tool loop:

1. send the conversation and the tool schemas to the model
2. if the model answers in text, that is the reply
3. if it asks for a tool, run it on the MCP server and send back the result
4. repeat, at most max_rounds times
"""

import copy
import json
from dataclasses import dataclass

from app.agents.context import TurnContext
from app.agents.prompts import PROMPT_VERSION
from app.agents.tool_client import McpToolClient, ToolSpec
from app.llm import ChatModel, ModelUnavailable, parse_arguments
from app.observability import AGENT_CALLS, LLM_CALLS, TOOL_CALLS
from app.redaction import mask_value
from app.sessions import view

INCOMPLETE_REPLY = "I could not finish that request. Please try asking in a simpler way."


def model_tool(spec: ToolSpec) -> dict:
    """The tool schema the model sees. customer_id is removed, so the model cannot choose whose data to read."""
    schema = copy.deepcopy(spec.input_schema)
    properties = schema.get("properties", {})
    properties.pop("customer_id", None)
    schema["required"] = [name for name in schema.get("required", []) if name != "customer_id"]
    schema.pop("title", None)
    for value in properties.values():
        value.pop("title", None)
    return {"type": "function", "function": {"name": spec.name, "description": spec.description, "parameters": schema}}


def _normalise(arguments: dict) -> dict:
    return {key: str(value).strip().lower() for key, value in arguments.items() if value is not None and key != "confirm"}


@dataclass
class SubAgent:
    name: str
    title: str
    server_name: str
    server: object
    prompt: str
    reads: frozenset[str]
    model: ChatModel
    max_rounds: int
    mcp_timeout_seconds: float = 15

    def tool_client(self) -> McpToolClient:
        return McpToolClient(self.server, self.mcp_timeout_seconds)

    async def run(self, ctx: TurnContext, conversation: list[dict]) -> str:
        AGENT_CALLS.labels(self.name).inc()
        ctx.record("agent_call", agent=self.name, prompt_version=PROMPT_VERSION)
        facts = view(ctx.state, self.reads)
        system = self.prompt
        if facts:
            system += "\nKnown facts from earlier in this conversation: " + json.dumps(facts)
        messages = [{"role": "system", "content": system}, *conversation]

        # The MCP client wraps any error raised inside it in an ExceptionGroup,
        # so the error is held until the connection has closed.
        failure: Exception | None = None
        reply = INCOMPLETE_REPLY
        async with self.tool_client() as tools:
            try:
                reply = await self._loop(ctx, tools, messages)
            except Exception as error:
                failure = error
        if failure is not None:
            raise failure
        return reply

    async def _loop(self, ctx: TurnContext, tools: McpToolClient, messages: list[dict]) -> str:
        specs = {}
        for spec in await tools.list_tools():
            if ctx.authorizer.allows_tool(self.name, spec.name):
                specs[spec.name] = spec
            else:
                ctx.record("tool_hidden", agent=self.name, tool=spec.name)
        model_tools = [model_tool(spec) for spec in specs.values()]

        for _ in range(self.max_rounds):
            message = await self._ask(ctx, messages, model_tools)
            calls = message.get("tool_calls") or []
            if not calls:
                content = str(message.get("content") or "").strip()
                if not content:
                    raise ModelUnavailable("The model returned an empty reply.")
                return content
            messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
            for call in calls:
                name, output = await self._run_call(ctx, tools, specs, call)
                messages.append({"role": "tool", "tool_name": name, "content": json.dumps(output)})

        ctx.record("agent_incomplete", agent=self.name)
        return INCOMPLETE_REPLY

    async def _ask(self, ctx: TurnContext, messages: list[dict], model_tools: list[dict]) -> dict:
        ctx.budget.charge_step(self.name)
        result = await self.model.chat(messages, tools=model_tools or None)
        LLM_CALLS.labels(self.name, self.model.provider, "ok").inc()
        ctx.budget.charge_tokens(self.name, self.model.provider, result.prompt_tokens, result.completion_tokens)
        ctx.record(
            "llm_call",
            agent=self.name,
            provider=self.model.provider,
            model=self.model.model,
            prompt_version=PROMPT_VERSION,
            messages=len(messages),
            tokens=result.prompt_tokens + result.completion_tokens,
        )
        return result.message

    async def _run_call(self, ctx: TurnContext, tools: McpToolClient, specs: dict[str, ToolSpec], call: dict):
        function = call.get("function") or {}
        name = str(function.get("name") or "")
        spec = specs.get(name)
        if spec is None:
            TOOL_CALLS.labels(self.name, self.server_name, name or "-", "denied").inc()
            ctx.record("tool_denied", agent=self.name, tool=name)
            return name, {"error": "That tool is not available to you."}
        try:
            arguments = parse_arguments(function.get("arguments", {}))
        except ValueError:
            ctx.record("tool_bad_arguments", agent=self.name, tool=name)
            return name, {"error": "The tool arguments were not valid."}

        properties = spec.input_schema.get("properties", {})
        requested_confirm = arguments.get("confirm") in (True, "true", "True")
        arguments = {
            key: value for key, value in arguments.items() if key in properties and key not in ("customer_id", "confirm")
        }
        is_write = "confirm" in properties
        confirmed = is_write and requested_confirm and self._approved(ctx, name, arguments)
        if is_write:
            arguments["confirm"] = confirmed

        ctx.budget.charge_tool(self.name, self.server_name)
        outcome = await tools.call_tool(name, {**arguments, "customer_id": ctx.identity.customer_id}, session_id=ctx.session_id)
        TOOL_CALLS.labels(self.name, self.server_name, name, "ok" if outcome.ok else "error").inc()
        ctx.record(
            "tool_call",
            agent=self.name,
            server=self.server_name,
            tool=name,
            ok=outcome.ok,
            argument_names=sorted(arguments),
            confirmed=confirmed if is_write else None,
        )
        if outcome.ok:
            self._remember(ctx, name, arguments, outcome.data, is_write)
        return name, outcome.data

    def _approved(self, ctx: TurnContext, tool: str, arguments: dict) -> bool:
        """A confirmed write needs a preview of the same request from an earlier turn."""
        pending = ctx.state.get("pending_action") or {}
        return (
            pending.get("agent") == self.name
            and pending.get("tool") == tool
            and int(pending.get("turn", ctx.turn)) < ctx.turn
            and _normalise(pending.get("arguments", {})) == _normalise(mask_value(arguments))
        )

    def _remember(self, ctx: TurnContext, tool: str, arguments: dict, data: dict, is_write: bool) -> None:
        """Propose shared-state updates. SessionPolicy decides what is actually stored."""
        account_ref = arguments.get("account_ref")
        if isinstance(account_ref, str):
            ctx.updates["selected_account_ref"] = account_ref
        if tool == "balance_enquiry" and len(data.get("accounts", [])) == 1:
            ctx.updates["selected_account_ref"] = data["accounts"][0]["account_ref"]
        if tool == "transaction_details":
            ctx.updates["last_transactions"] = data.get("transactions", [])
        if is_write:
            if data.get("status") == "needs_confirmation":
                request = {key: value for key, value in arguments.items() if key != "confirm"}
                ctx.updates["pending_action"] = {"agent": self.name, "tool": tool, "arguments": request, "turn": ctx.turn}
            elif data.get("status") == "done":
                ctx.updates["pending_action"] = None
