"""Coordinator Agent (Step 4).

It reads the question, picks one or more sub-agents, runs them, and joins their
answers. It holds no bank tools. Routing uses the third-party model, so the
routing prompt only ever contains redacted text (Step 10). Answers that need
customer data use the self-hosted model inside each sub-agent.
"""

import json
import re

from app.agents import prompts
from app.agents.context import TurnContext, TurnResult
from app.agents.subagent import SubAgent
from app.cost import BudgetExceeded
from app.llm import ChatModel, ModelUnavailable, RedactingClient, build_models
from app.observability import LLM_CALLS

AGENT_ORDER = ("accounts", "transactions", "service")
HISTORY_FOR_AGENTS = 10
HISTORY_FOR_ROUTER = 4
STOPPED_REPLY = "I had to stop because this request needed too many steps. Please ask one thing at a time."
WITHHELD_REPLY = "I can't share how I'm set up, but I'm happy to help with your accounts."


def _prompt_sentences() -> tuple[str, ...]:
    sentences = set()
    for prompt in prompts.ALL:
        for sentence in re.split(r"(?<=[.!?:])\s+|\n", prompt):
            sentence = sentence.strip().lower()
            if len(sentence) >= 30:
                sentences.add(sentence.rstrip(".:"))
    return tuple(sentences)


_PROMPT_SENTENCES = _prompt_sentences()


def leaks_instructions(reply: str) -> bool:
    """Output guard: a reply that repeats any sentence of the system prompts is never sent."""
    text = " ".join(reply.lower().split())
    return any(sentence in text for sentence in _PROMPT_SENTENCES)


class Coordinator:
    def __init__(self, router: RedactingClient, general: ChatModel, agents: dict[str, SubAgent]):
        self.router = router
        self.general = general
        self.agents = agents

    async def handle(self, ctx: TurnContext, history: list[dict], user_text: str) -> TurnResult:
        conversation = [*history[-HISTORY_FOR_AGENTS:], {"role": "user", "content": user_text}]
        answered: list[str] = []
        replies: list[str] = []
        try:
            for name in await self._route(ctx, conversation):
                answer = await self.agents[name].run(ctx, conversation)
                if answer.strip().strip(".").upper() == prompts.SKIP:
                    ctx.record("agent_skipped", agent=name)
                    continue
                answered.append(name)
                replies.append(answer)
            if not replies:
                replies.append(await self._general_reply(ctx, conversation))
        except BudgetExceeded as stop:
            ctx.record("turn_stopped", limit=stop.limit)
            replies.append(STOPPED_REPLY)
        reply = "\n\n".join(replies)
        if leaks_instructions(reply):
            ctx.record("reply_withheld", reason="instructions")
            reply = WITHHELD_REPLY
        return TurnResult(reply=reply, agents=answered, trace=ctx.trace)

    async def _route(self, ctx: TurnContext, conversation: list[dict]) -> list[str]:
        router = self.router.for_names(_name_parts(ctx.identity.name))
        messages = [{"role": "system", "content": prompts.ROUTER}, *conversation[-HISTORY_FOR_ROUTER:]]
        ctx.budget.charge_step("coordinator")
        result = await router.chat(messages, json_mode=True)
        LLM_CALLS.labels("coordinator", router.provider, "ok").inc()
        ctx.budget.charge_tokens("coordinator", router.provider, result.prompt_tokens, result.completion_tokens)

        chosen = _parse_agents(str(result.message.get("content") or ""))
        if chosen is None:
            ctx.record("route_unparsed", provider=router.provider)
            chosen = []
        pending = ctx.state.get("pending_action") or {}
        if not chosen and pending.get("agent") in self.agents:
            chosen = [pending["agent"]]
        allowed = [name for name in chosen if name in self.agents and ctx.authorizer.allows_agent(name)]
        ctx.record("route", agents=allowed, provider=router.provider, prompt_version=prompts.PROMPT_VERSION)
        return allowed

    async def _general_reply(self, ctx: TurnContext, conversation: list[dict]) -> str:
        ctx.budget.charge_step("coordinator")
        result = await self.general.chat([{"role": "system", "content": prompts.GENERAL}, *conversation])
        LLM_CALLS.labels("coordinator", self.general.provider, "ok").inc()
        ctx.budget.charge_tokens("coordinator", self.general.provider, result.prompt_tokens, result.completion_tokens)
        content = str(result.message.get("content") or "").strip()
        if not content:
            raise ModelUnavailable("The model returned an empty reply.")
        return content


def _parse_agents(content: str) -> list[str] | None:
    try:
        data = json.loads(content)
    except ValueError:
        return None
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, list):
        return None
    wanted = {str(agent).strip().lower() for agent in agents}
    return [name for name in AGENT_ORDER if name in wanted]


def _name_parts(name: str) -> tuple[str, ...]:
    return (name,) if name else ()


def build_coordinator(settings, servers: dict[str, object] | None = None) -> Coordinator:
    """Wire the coordinator to the three MCP servers. `servers` overrides the URLs in tests and evals."""
    self_hosted, router = build_models(settings)
    servers = servers or {
        "accounts": settings.accounts_mcp_url,
        "transactions": settings.transactions_mcp_url,
        "service": settings.service_mcp_url,
    }

    def agent(name, title, server_name, prompt, reads):
        return SubAgent(
            name=name,
            title=title,
            server_name=server_name,
            server=servers[name],
            prompt=prompt,
            reads=reads,
            model=self_hosted,
            max_rounds=settings.max_tool_rounds,
            mcp_timeout_seconds=settings.mcp_timeout_seconds,
        )

    agents = {
        "accounts": agent("accounts", "Accounts Agent", "accounts-mcp", prompts.ACCOUNTS, frozenset({"selected_account_ref"})),
        "transactions": agent(
            "transactions",
            "Transaction Agent",
            "transactions-mcp",
            prompts.TRANSACTIONS,
            frozenset({"selected_account_ref", "last_transactions"}),
        ),
        "service": agent(
            "service", "Service Agent", "service-mcp", prompts.SERVICE, frozenset({"selected_account_ref", "pending_action"})
        ),
    }
    return Coordinator(router=router, general=self_hosted, agents=agents)
