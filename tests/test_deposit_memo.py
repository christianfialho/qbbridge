"""
Pure-Python checks that a header memo reaches the Deposit add request.

Deposit's header_order previously omitted header_memo, so the memo was dropped
without an error. These tests build the XML only and never touch QuickBooks.
"""

from qbbridge_mcp.qbxml import TxnLine, build_add_request


def test_deposit_request_includes_header_memo():
    xml = build_add_request(
        "Deposit", 1, account="Bank", txn_date="2026-12-01",
        lines=[TxnLine(account="Sales", amount=10.0)],
        header_memo="Week of Dec 1 batch",
    )
    assert "<Memo>Week of Dec 1 batch</Memo>" in xml
    # the header memo sits before the line items, not inside a line
    assert xml.index("<Memo>Week of Dec 1 batch</Memo>") < xml.index("<DepositLineAdd>")


def test_deposit_without_memo_has_no_memo_element():
    xml = build_add_request(
        "Deposit", 1, account="Bank", txn_date="2026-12-01",
        lines=[TxnLine(account="Sales", amount=10.0)],
    )
    assert "<Memo>" not in xml


def test_check_header_memo_unchanged():
    xml = build_add_request(
        "Check", 1, account="Bank", txn_date="2026-12-01",
        lines=[TxnLine(account="Expense", amount=5.0)],
        header_memo="check memo",
    )
    assert "<Memo>check memo</Memo>" in xml
