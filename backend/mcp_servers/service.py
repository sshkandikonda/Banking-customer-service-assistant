"""Service MCP Server: address, cheque book, KYC, and credit card limit (Step 7's high-risk tool).

Every tool here changes customer data. Called with confirm=false it only returns
a summary for the customer to approve.
"""

from mcp.server.mcpserver import MCPServer

from bank import store
from mcp_servers.common import bank_tool, run

server = MCPServer("service", instructions="Service requests that change customer data.")


@server.tool()
@bank_tool
def change_of_address(customer_id: str, new_address: str, confirm: bool = False) -> dict:
    """Change the registered address. new_address must include the 6-digit PIN code.

    Call with confirm=false first to get a summary. Use confirm=true only after the customer agreed.
    """
    return store.change_of_address(customer_id, new_address, confirm)


@server.tool()
@bank_tool
def cheque_book_request(
    customer_id: str,
    account_ref: str | None = None,
    leaves: int = 25,
    confirm: bool = False,
) -> dict:
    """Order a cheque book (25 or 50 leaves) delivered to the registered address.

    account_ref is required when the customer has more than one account. Call with confirm=false
    first to get a summary. Use confirm=true only after the customer agreed.
    """
    return store.cheque_book_request(customer_id, account_ref, leaves, confirm)


@server.tool()
@bank_tool
def kyc_update(customer_id: str, document_type: str, document_last4: str, confirm: bool = False) -> dict:
    """Submit a KYC document for review. document_type is aadhaar, pan, or passport.

    document_last4 is only the last 4 characters of the document number, never the full number.
    Call with confirm=false first to get a summary. Use confirm=true only after the customer agreed.
    """
    return store.kyc_update(customer_id, document_type, document_last4, confirm)


@server.tool()
@bank_tool
def increase_credit_card_limit(
    customer_id: str,
    new_limit: float,
    card_ref: str | None = None,
    confirm: bool = False,
) -> dict:
    """Raise the credit card limit, up to twice the current limit.

    Call with confirm=false first to get a summary. Use confirm=true only after the customer agreed.
    """
    return store.increase_credit_card_limit(customer_id, new_limit, card_ref, confirm)


if __name__ == "__main__":
    run(server, default_port=9003)
