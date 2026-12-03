"""
expected_company_file gate on every QuickBooks write tool.

Every write must name the company file it expects. The call is refused when
the name is missing, empty, or different from the file QuickBooks reports.
These tests use fake sessions and never reach QuickBooks.
"""

import pytest

import qbbridge_mcp.server as server

WRITE_TOOLS = {
    "qb_add_transaction": dict(
        txn_type="Check", account="Bank", txn_date="2026-12-01",
        lines=[{"account": "Expense", "amount": 1.0}],
    ),
    "qb_split_journal_entry_line": dict(
        txn_id="TXN1", target_line_id="LINE1",
        splits=[{"account": "Sales A", "amount": 0.5}, {"account": "Sales B", "amount": 0.5}],
    ),
    "qb_modify_transaction_line": dict(
        txn_type="Check", txn_id="TXN1", edit_sequence="2", line_id="LINE1",
        new_account="Expense", new_amount=1.0,
        original_account="Expense", original_amount=1.0,
    ),
    "qb_delete_transaction": dict(
        txn_type="Check", txn_id="TXN1",
        before_snapshot={"account": "Bank", "payee": None, "refnum": None, "txn_date": "2026-12-01",
                        "header_memo": None, "lines": [{"account": "Expense", "amount": 1.0, "memo": None}]},
    ),
    "qb_add_vendor": dict(name="Acme Supply"),
}

OPEN_FILE = r"C:\Books\Client A.qbw"
OTHER_FILE = r"C:\Books\Client B.qbw"


class Reached(Exception):
    """Raised by the fake session to show a call got past the gate."""


class FakeSession:
    """Reports one open file. Any QuickBooks call records itself and fails."""

    def __init__(self, company_file):
        self.company_file = company_file
        self.calls = []

    def current_company_file(self):
        return self.company_file

    def _sent(self, *args, **kwargs):
        self.calls.append(args)
        raise Reached()

    send = _sent
    send_single = _sent


def _tool_fn(name):
    obj = getattr(server, name)
    return getattr(obj, "fn", obj)


@pytest.fixture
def runs_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path)
    return tmp_path


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_missing_expected_file_is_a_signature_error(monkeypatch, name):
    session = FakeSession(OPEN_FILE)
    monkeypatch.setattr(server, "_session", session)

    with pytest.raises(TypeError, match="expected_company_file"):
        _tool_fn(name)(**WRITE_TOOLS[name])

    assert session.calls == []


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_empty_expected_file_is_refused_before_quickbooks(monkeypatch, name):
    session = FakeSession(OPEN_FILE)
    monkeypatch.setattr(server, "_session", session)

    with pytest.raises(ValueError, match="expected_company_file is required"):
        _tool_fn(name)(expected_company_file="", **WRITE_TOOLS[name])

    assert session.calls == []


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_mismatch_is_refused_before_quickbooks(monkeypatch, runs_dir, name):
    session = FakeSession(OTHER_FILE)
    monkeypatch.setattr(server, "_session", session)

    with pytest.raises(ValueError, match="Refusing to proceed") as exc:
        _tool_fn(name)(expected_company_file=OPEN_FILE, **WRITE_TOOLS[name])

    assert OPEN_FILE in str(exc.value)
    assert OTHER_FILE in str(exc.value)
    assert session.calls == []
    assert list(runs_dir.iterdir()) == []  # no undo log written for a refused call


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_matching_file_gets_past_the_gate(monkeypatch, runs_dir, name):
    """A match reaches QuickBooks. The fake session stops the call there."""
    session = FakeSession(OPEN_FILE)
    monkeypatch.setattr(server, "_session", session)

    with pytest.raises(Reached):
        _tool_fn(name)(expected_company_file=OPEN_FILE, **WRITE_TOOLS[name])

    assert len(session.calls) == 1


def test_revert_still_requires_expected_file(monkeypatch):
    """qb_revert_run keeps its own message, unchanged by the write-tool gate."""
    monkeypatch.setattr(server, "_session", FakeSession(OPEN_FILE))

    with pytest.raises(ValueError, match="expected_company_file is required for qb_revert_run"):
        server.qb_revert_run("log.jsonl", "")
