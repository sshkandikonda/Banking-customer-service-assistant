import pytest

from bank import store
from bank.store import BankError

pytestmark = pytest.mark.usefixtures("fresh_bank")


def test_balance_lists_every_account():
    result = store.balance_enquiry("cust_102")
    assert [a["account_ref"] for a in result["accounts"]] == ["acc_2", "acc_3"]


def test_transaction_search_matches_description():
    result = store.transaction_details("cust_101", description="unknown")
    assert [t["amount"] for t in result["transactions"]] == [-890.0]


def test_transaction_search_matches_amount():
    result = store.transaction_details("cust_101", amount=890)
    assert [t["description"] for t in result["transactions"]] == ["UNKNOWN MERCHANT 4412"]


def test_transactions_are_newest_first_across_accounts():
    dates = [t["date"] for t in store.transaction_details("cust_102", limit=20)["transactions"]]
    assert dates == sorted(dates, reverse=True)


def test_unknown_customer_is_refused():
    with pytest.raises(BankError):
        store.balance_enquiry("cust_999")


def test_two_accounts_need_a_choice():
    with pytest.raises(BankError, match="Which account"):
        store.cheque_book_request("cust_102")


def _count(owner, table):
    return owner.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]  # noqa: S608


def test_preview_changes_nothing(owner):
    requests, audit = _count(owner, "service_requests"), _count(owner, "audit_log")
    result = store.cheque_book_request("cust_103")
    assert result["status"] == "needs_confirmation"
    assert _count(owner, "service_requests") == requests
    assert _count(owner, "audit_log") == audit


def test_confirmed_cheque_book_goes_to_registered_address(owner):
    audit = _count(owner, "audit_log")
    result = store.cheque_book_request("cust_103", confirm=True)
    assert result["status"] == "done"
    assert "Kochi" in result["deliver_to"]
    saved = owner.execute("SELECT kind FROM service_requests WHERE customer_id = 'cust_103'").fetchall()
    assert [r["kind"] for r in saved] == ["cheque_book"]
    assert _count(owner, "audit_log") == audit + 1


def test_confirmed_write_and_audit_row_are_one_transaction(owner, monkeypatch):
    """If the audit append fails, the change is rolled back."""

    def broken(*_args, **_kwargs):
        raise RuntimeError("audit down")

    monkeypatch.setattr(store, "_audit", broken)
    before = owner.execute("SELECT address FROM customers WHERE id = 'cust_101'").fetchone()["address"]
    with pytest.raises(RuntimeError):
        store.change_of_address("cust_101", "22 New Street, Pune 411001", confirm=True)
    after = owner.execute("SELECT address FROM customers WHERE id = 'cust_101'").fetchone()["address"]
    assert before == after
    assert _count(owner, "service_requests") == 0


def test_credit_limit_change_is_applied_and_audited(owner):
    result = store.increase_credit_card_limit("cust_102", 200000, confirm=True)
    assert result["credit_limit"] == 200000.0
    assert float(owner.execute("SELECT credit_limit FROM cards WHERE card_ref = 'card_1'").fetchone()["credit_limit"]) == 200000.0
    row = owner.execute(
        "SELECT details FROM audit_log WHERE action = 'increase_credit_card_limit' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["details"]["to"] == 200000.0
    assert "address" not in str(row["details"])


def test_search_text_is_not_a_pattern():
    assert store.transaction_details("cust_101", description="%")["matched"] == 0


def test_credit_limit_cannot_more_than_double():
    with pytest.raises(BankError):
        store.increase_credit_card_limit("cust_102", 400000)


def test_address_needs_pin_code():
    with pytest.raises(BankError):
        store.change_of_address("cust_101", "Somewhere in Pune")
