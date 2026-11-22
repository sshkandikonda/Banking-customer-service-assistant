"""Accounts MCP Server: balance enquiry only."""

from mcp.server.mcpserver import MCPServer

from bank import store
from mcp_servers.common import bank_tool, run

server = MCPServer("accounts", instructions="Read-only account balances.")


@server.tool()
@bank_tool
def balance_enquiry(customer_id: str, account_type: str | None = None) -> dict:
    """Return the customer's accounts with their reference, type, currency, and current balance.

    account_type is "savings" or "current". Set it when the customer names the type of account;
    leave it out to list every account.
    """
    return store.balance_enquiry(customer_id, account_type)


if __name__ == "__main__":
    run(server, default_port=9001)
