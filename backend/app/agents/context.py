"""Everything one chat turn carries from agent to agent."""

from dataclasses import dataclass, field

from app.auth import Identity
from app.authz import Authorizer
from app.cost import CostTracker
from app.observability import event


@dataclass
class TurnContext:
    identity: Identity
    authorizer: Authorizer
    budget: CostTracker
    state: dict
    turn: int
    updates: dict = field(default_factory=dict)
    trace: list[dict] = field(default_factory=list)
    session_id: str = ""

    def record(self, kind: str, **fields) -> None:
        self.trace.append({"kind": kind, **fields})
        event(kind, **fields)


@dataclass
class TurnResult:
    reply: str
    agents: list[str]
    trace: list[dict]
