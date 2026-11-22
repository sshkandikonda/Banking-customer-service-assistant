"""Transactions MCP Server: transaction details and statement requests."""

from mcp.server.mcpserver import MCPServer

from bank import store
from mcp_servers.common import bank_tool, run

server = MCPServer("transactions", instructions="Transactions and statements.")


@server.tool()
@bank_tool
def transaction_details(
    customer_id: str,
    account_ref: str | None = None,
    description: str | None = None,
    amount: float | None = None,
    limit: int = 5,
) -> dict:
    """List recent transactions, newest first.

    account_ref limits the search to one account, for example acc_1. Leave it out to search
    every account. description is a case-insensitive text match on the narration, for example
    "swiggy"; it is not for amounts. amount matches a debit or credit of that value, for example
    890 finds a debit of -890.00. limit is how many to return, from 1 to 20.
    """
    return store.transaction_details(customer_id, account_ref, description, amount, limit)


@server.tool()
@bank_tool
def statement_request(customer_id: str, account_ref: str | None = None, months: int = 3) -> dict:
    """Email an account statement to the registered email address.

    months is 1, 3, 6, or 12. account_ref is required when the customer has more than one account.
    """
    return store.statement_request(customer_id, account_ref, months)


if __name__ == "__main__":
    run(server, default_port=9002)
