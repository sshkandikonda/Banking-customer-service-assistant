"""Authorisation (Step 7): what may this customer do?

Being signed in is not enough. This table decides which agent may use which
tool, and which tools need an extra entitlement. Anything not listed is denied,
including a tool an MCP server adds later without updating this table.
"""

from app.auth import Identity

AGENT_TOOLS: dict[str, frozenset[str]] = {
    "accounts": frozenset({"balance_enquiry"}),
    "transactions": frozenset({"transaction_details", "statement_request"}),
    "service": frozenset({"change_of_address", "cheque_book_request", "kyc_update", "increase_credit_card_limit"}),
}

REQUIRED_ENTITLEMENT: dict[str, str] = {
    "increase_credit_card_limit": "credit_limit_increase",
}


class Authorizer:
    def __init__(self, identity: Identity):
        self._identity = identity

    def allows_agent(self, agent: str) -> bool:
        return agent in AGENT_TOOLS

    def allows_tool(self, agent: str, tool: str) -> bool:
        if tool not in AGENT_TOOLS.get(agent, frozenset()):
            return False
        needed = REQUIRED_ENTITLEMENT.get(tool)
        return needed is None or needed in self._identity.entitlements
