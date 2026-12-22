"""
Pure-Python test that qb_query_transactions returns per-line records with
TxnLineID, so callers can drive qb_modify_transaction_line and
qb_split_journal_entry_line over MCP without a raw-QBXML side channel.

Never touches QuickBooks: the module-level _session is swapped for a fake
whose send() returns canned QBXML.
"""

import pytest

import qbbridge_mcp.server as server

CHECK_RESPONSE = """
<CheckRs>
<CheckRet>
  <TxnID>9A-1</TxnID><EditSequence>111</EditSequence><TxnDate>2026-12-21</TxnDate>
  <Amount>3.33</Amount>
  <ExpenseLineRet><TxnLineID>7</TxnLineID><AccountRef><ListID>8000-1</ListID><FullName>Bond Expense</FullName></AccountRef><Amount>3.33</Amount><Memo>l1</Memo></ExpenseLineRet>
  <ExpenseLineRet><TxnLineID>8</TxnLineID><AccountRef><FullName>Bond Expense</FullName></AccountRef><Amount>0.00</Amount></ExpenseLineRet>
</CheckRet>
</CheckRs>"""

JE_RESPONSE = """
<JournalEntryRs>
<JournalEntryRet>
  <TxnID>9B-2</TxnID><EditSequence>222</EditSequence><TxnDate>2026-12-21</TxnDate>
  <JournalDebitLine><TxnLineID>9</TxnLineID><AccountRef><FullName>Bond Expense</FullName></AccountRef><Amount>5.00</Amount><Memo>d</Memo></JournalDebitLine>
  <JournalCreditLine><TxnLineID>10</TxnLineID><AccountRef><FullName>Owners Equity</FullName></AccountRef><Amount>5.00</Amount></JournalCreditLine>
</JournalEntryRet>
</JournalEntryRs>"""


class FakeSession:
    def __init__(self, resp):
        self.resp = resp
        self.company_file = r"C:\Books\T.qbw"

    def send(self, qbxml):
        return self.resp


@pytest.fixture
def fake_query(monkeypatch):
    def install(resp):
        monkeypatch.setattr(server, "_session", FakeSession(resp))
        monkeypatch.setattr(server, "_company_file_state", {"open": True}, raising=False)
        monkeypatch.setattr(server, "_require_company_file", lambda: None)
    return install


def test_check_query_returns_line_ids(fake_query):
    fake_query(CHECK_RESPONSE)
    rows = server.qb_query_transactions("Check", date_from="2026-12-21", date_to="2026-12-21")
    assert len(rows) == 1
    lines = rows[0]["lines"]
    assert [l["line_id"] for l in lines] == ["7", "8"]
    assert lines[0]["account"] == "Bond Expense"
    assert lines[0]["amount"] == "3.33"
    assert lines[0]["memo"] == "l1"
    assert lines[0]["kind"] is None
    assert rows[0]["txn_id"] == "9A-1"


def test_journal_query_returns_debit_credit_kinds(fake_query):
    fake_query(JE_RESPONSE)
    rows = server.qb_query_transactions("JournalEntry")
    lines = rows[0]["lines"]
    assert [(l["kind"], l["line_id"]) for l in lines] == [("debit", "9"), ("credit", "10")]
