"""
Tests for the session guard in server.py: every QuickBooks tool refuses to
run until qb_open_company_file has selected a company file for this session.

These use a stub session and never reach QuickBooks.
"""

import inspect

import pytest

import qbbridge_mcp.server as server

GUARDED = [
    "qb_company_info",
    "qb_list_accounts",
    "qb_list_vendors",
    "qb_vendor_history",
    "qb_query_transactions",
    "qb_check_duplicate",
    "qb_add_transaction",
    "qb_split_journal_entry_line",
    "qb_modify_transaction_line",
    "qb_delete_transaction",
    "qb_add_vendor",
    "qb_revert_run",
]

NOT_GUARDED = ["qb_open_company_file", "qb_close_company_file", "qb_list_runs"]

MESSAGE = "No company file open in this session. Call qb_open_company_file first."


class StubSession:
    """Fails the test if any QuickBooks call gets through."""

    def __init__(self, company_file=""):
        self.company_file = company_file

    def _forbidden(self, *args, **kwargs):
        raise AssertionError("QuickBooks was reached without a company file")

    current_company_file = _forbidden
    send = _forbidden
    send_single = _forbidden
    open_company_file = _forbidden
    close_company_file = _forbidden


def _dummy_args(name):
    """Pass a placeholder for every required parameter. The guard fires
    before any parameter is used, so the values never matter."""
    sig = inspect.signature(_tool_fn(name))
    return {p.name: "x" for p in sig.parameters.values() if p.default is inspect.Parameter.empty}


def _tool_fn(name):
    """The plain function behind a @mcp.tool() registration, if it wraps one."""
    obj = getattr(server, name)
    return getattr(obj, "fn", obj)


@pytest.mark.parametrize("name", GUARDED)
def test_guarded_tool_refuses_without_open_file(monkeypatch, name):
    monkeypatch.setattr(server, "_session", StubSession(""))

    with pytest.raises(ValueError, match="Call qb_open_company_file first"):
        _tool_fn(name)(**_dummy_args(name))


@pytest.mark.parametrize("name", GUARDED)
def test_guard_message_is_exact(monkeypatch, name):
    monkeypatch.setattr(server, "_session", StubSession(""))

    with pytest.raises(ValueError) as exc:
        _tool_fn(name)(**_dummy_args(name))

    assert str(exc.value) == MESSAGE


def test_guard_passes_once_a_file_is_selected(monkeypatch):
    session = StubSession(r"C:\Books\Client A.qbw")
    monkeypatch.setattr(server, "_session", session)

    # The guard itself must not raise. The next call hits the stub, which
    # raises its own AssertionError, proving the guard let the call through.
    with pytest.raises(AssertionError, match="QuickBooks was reached"):
        server.qb_company_info()


def test_open_and_close_are_not_guarded(monkeypatch):
    calls = []

    class OpenCloseSession(StubSession):
        def open_company_file(self, path):
            calls.append(("open", path))
            self.company_file = path
            return path

        def close_company_file(self):
            calls.append(("close",))
            self.company_file = ""

    monkeypatch.setattr(server, "_session", OpenCloseSession(""))

    assert server.qb_open_company_file(r"C:\Books\Client A.qbw") == {
        "company_file": r"C:\Books\Client A.qbw"
    }
    assert server.qb_close_company_file() == {"company_file": ""}
    assert calls == [("open", r"C:\Books\Client A.qbw"), ("close",)]


def test_close_then_call_refuses_instead_of_using_open_file(monkeypatch):
    session = StubSession(r"C:\Books\Client A.qbw")
    monkeypatch.setattr(server, "_session", session)

    session.company_file = ""  # what qb_close_company_file does

    with pytest.raises(ValueError, match="Call qb_open_company_file first"):
        server.qb_list_accounts()


def test_list_runs_is_not_guarded(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "_session", StubSession(""))
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path)

    assert server.qb_list_runs() == []


def test_guard_list_matches_registered_tools():
    """Every tool in server.py is either guarded or explicitly exempt."""
    registered = {
        name
        for name, obj in vars(server).items()
        if name.startswith("qb_") and callable(getattr(obj, "fn", obj))
    }

    assert registered == set(GUARDED) | set(NOT_GUARDED)


class OpenFileSession(StubSession):
    """A session with a file open; QuickBooks calls are still forbidden."""

    def current_company_file(self):
        return self.company_file


def test_revert_requires_expected_company_file(monkeypatch):
    monkeypatch.setattr(server, "_session", OpenFileSession(r"C:\Books\Client A.qbw"))
    monkeypatch.setattr(server, "revert_run", lambda *a, **k: pytest.fail("revert ran"))

    with pytest.raises(ValueError, match="expected_company_file is required"):
        server.qb_revert_run("log.jsonl", "")


def test_revert_refuses_when_a_different_file_is_open(monkeypatch):
    monkeypatch.setattr(server, "_session", OpenFileSession(r"C:\Books\Client B.qbw"))
    monkeypatch.setattr(server, "revert_run", lambda *a, **k: pytest.fail("revert ran"))

    with pytest.raises(ValueError, match="Client A"):
        server.qb_revert_run("log.jsonl", r"C:\Books\Client A.qbw")


def test_revert_runs_when_expected_file_matches(monkeypatch):
    monkeypatch.setattr(server, "_session", OpenFileSession(r"C:\Books\Client A.qbw"))
    seen = []
    monkeypatch.setattr(server, "revert_run", lambda path, send, dry_run=False: seen.append((path, dry_run)) or [])

    result = server.qb_revert_run("log.jsonl", r"C:\Books\Client A.qbw", dry_run=True)

    assert result == {"reverted": 0, "failed": 0, "details": []}
    assert seen == [("log.jsonl", True)]
