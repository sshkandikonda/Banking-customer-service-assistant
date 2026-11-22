"""Cost tracker (Step 13).

A bill triples when an agent loops. The tracker counts model steps, tool calls,
and tokens for the current turn and for the whole conversation, attributes them
to an agent and an MCP server, and stops the turn when a cap is reached.
"""

from dataclasses import dataclass, field

from app.observability import BUDGET_STOPS, LLM_TOKENS, event


@dataclass(frozen=True)
class Limits:
    max_steps_per_turn: int
    max_tool_calls_per_turn: int
    max_tokens_per_turn: int
    max_tokens_per_session: int


class BudgetExceeded(Exception):
    def __init__(self, limit: str):
        super().__init__(limit)
        self.limit = limit


@dataclass
class CostTracker:
    limits: Limits
    session_tokens: int = 0
    session_tool_calls: int = 0
    steps: int = 0
    tool_calls: int = 0
    tokens: int = 0
    by_agent: dict[str, dict[str, int]] = field(default_factory=dict)
    by_server: dict[str, int] = field(default_factory=dict)

    @classmethod
    def for_session(cls, limits: Limits, usage: dict | None) -> "CostTracker":
        usage = usage or {}
        return cls(limits, session_tokens=int(usage.get("tokens", 0)), session_tool_calls=int(usage.get("tool_calls", 0)))

    def session_exhausted(self) -> bool:
        return self.session_tokens >= self.limits.max_tokens_per_session

    def charge_step(self, agent: str) -> None:
        self.steps += 1
        self._agent(agent)["steps"] += 1
        if self.steps > self.limits.max_steps_per_turn:
            self._stop("steps_per_turn")

    def charge_tokens(self, agent: str, provider: str, prompt_tokens: int, completion_tokens: int) -> None:
        total = prompt_tokens + completion_tokens
        self.tokens += total
        self.session_tokens += total
        self._agent(agent)["tokens"] += total
        LLM_TOKENS.labels(agent, provider, "prompt").inc(prompt_tokens)
        LLM_TOKENS.labels(agent, provider, "completion").inc(completion_tokens)
        if self.tokens > self.limits.max_tokens_per_turn:
            self._stop("tokens_per_turn")
        if self.session_tokens > self.limits.max_tokens_per_session:
            self._stop("tokens_per_session")

    def charge_tool(self, agent: str, server: str) -> None:
        self.tool_calls += 1
        self.session_tool_calls += 1
        self._agent(agent)["tool_calls"] += 1
        self.by_server[server] = self.by_server.get(server, 0) + 1
        if self.tool_calls > self.limits.max_tool_calls_per_turn:
            self._stop("tool_calls_per_turn")

    def session_usage(self) -> dict:
        return {"tokens": self.session_tokens, "tool_calls": self.session_tool_calls}

    def summary(self) -> dict:
        return {
            "steps": self.steps,
            "tool_calls": self.tool_calls,
            "tokens": self.tokens,
            "by_agent": self.by_agent,
            "by_server": self.by_server,
            "session": self.session_usage(),
        }

    def _agent(self, agent: str) -> dict[str, int]:
        return self.by_agent.setdefault(agent, {"steps": 0, "tool_calls": 0, "tokens": 0})

    def _stop(self, limit: str) -> None:
        BUDGET_STOPS.labels(limit).inc()
        event("budget_exceeded", limit=limit, usage=self.summary())
        raise BudgetExceeded(limit)
