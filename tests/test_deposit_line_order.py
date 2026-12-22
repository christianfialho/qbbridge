"""
Element order inside a DepositLineAdd.

Intuit's qbXML 16.0 schema lists DepositLineAdd as ... AccountRef, Memo, ...,
Amount, so Memo must come before Amount. Check's ExpenseLineAdd keeps its own
tested order (Amount before Memo). These tests build XML only, never QuickBooks.
"""

from qbbridge_mcp.qbxml import TxnLine, build_add_request


def _line_xml(txn_type, memo):
    xml = build_add_request(
        txn_type, 1, account="Bank", txn_date="2026-12-01",
        lines=[TxnLine(account="Sales", amount=10.0, memo=memo)],
    )
    start = xml.index("<" + ("DepositLineAdd" if txn_type == "Deposit" else "ExpenseLineAdd") + ">")
    return xml[start:]


def test_deposit_line_puts_memo_before_amount():
    line = _line_xml("Deposit", "Lunch")
    assert line.index("<AccountRef>") < line.index("<Memo>Lunch</Memo>") < line.index("<Amount>10.00</Amount>")


def test_deposit_line_without_memo_has_no_memo_element():
    xml = build_add_request(
        "Deposit", 1, account="Bank", txn_date="2026-12-01",
        lines=[TxnLine(account="Sales", amount=10.0)],
    )
    assert "<Memo>" not in xml


def test_check_line_keeps_amount_before_memo():
    line = _line_xml("Check", "Lunch")
    assert line.index("<Amount>10.00</Amount>") < line.index("<Memo>Lunch</Memo>")
