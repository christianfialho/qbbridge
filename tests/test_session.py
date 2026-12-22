"""
Pure-Python tests for company-file selection in QuickBooksSession.

These never touch QuickBooks. A fake win32com.client module is installed in
sys.modules, so the tests run on any OS.
"""

import sys
import types

import pytest

from qbbridge_mcp.qbxml import QuickBooksSession


class FakeQB:
    """Stands in for QBXMLRP2.RequestProcessor. `open_files` is the set of
    paths QuickBooks will accept; `refuse` makes BeginSession raise for that
    path, as a real QuickBooks would when the file cannot be opened."""

    def __init__(self, state):
        self.state = state

    def OpenConnection(self, _a, _b):
        pass

    def BeginSession(self, path, _mode):
        self.state["begin_calls"].append(path)
        if path in self.state["refuse"]:
            raise RuntimeError("fake COM: cannot open " + path)
        # `report_as` lets a test make QuickBooks report a different file than
        # the one requested, as happens when another file is already open.
        reported = self.state["report_as"].get(path, path)
        self.state["current"] = reported or self.state["default_open"]
        return "ticket"

    def GetCurrentCompanyFileName(self, _ticket):
        return self.state["current"]

    def EndSession(self, _ticket):
        pass

    def CloseConnection(self):
        pass


@pytest.fixture
def fake_qb(monkeypatch):
    state = {
        "begin_calls": [],
        "refuse": set(),
        "report_as": {},
        "current": "",
        "default_open": r"C:\Books\Default.qbw",
    }
    client = types.ModuleType("win32com.client")
    client.Dispatch = lambda _progid: FakeQB(state)
    pkg = types.ModuleType("win32com")
    pkg.client = client
    monkeypatch.setitem(sys.modules, "win32com", pkg)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    return state


def test_open_passes_active_path_to_begin_session(fake_qb):
    session = QuickBooksSession()
    path = r"C:\Books\Client A.qbw"

    session.open_company_file(path)
    session.current_company_file()

    assert fake_qb["begin_calls"][-1] == path


def test_close_resets_path_so_begin_session_gets_empty_string(fake_qb):
    session = QuickBooksSession()
    session.open_company_file(r"C:\Books\Client A.qbw")

    session.close_company_file()
    session.current_company_file()

    assert session.company_file == ""
    assert fake_qb["begin_calls"][-1] == ""


def test_failed_open_leaves_previous_path_in_place(fake_qb):
    session = QuickBooksSession()
    previous = r"C:\Books\Client A.qbw"
    session.open_company_file(previous)

    failing = r"C:\Books\Client B.qbw"
    fake_qb["refuse"].add(failing)
    with pytest.raises(RuntimeError):
        session.open_company_file(failing)

    assert session.company_file == previous


def test_mismatch_after_open_keeps_previous_path(fake_qb):
    session = QuickBooksSession()
    previous = r"C:\Books\Client A.qbw"
    session.open_company_file(previous)

    requested = r"C:\Books\Client B.qbw"
    fake_qb["report_as"][requested] = r"C:\Books\Client C.qbw"
    with pytest.raises(ValueError, match="Client C"):
        session.open_company_file(requested)

    assert session.company_file == previous


def test_mismatch_on_first_open_leaves_path_empty(fake_qb):
    session = QuickBooksSession()

    requested = r"C:\Books\Client B.qbw"
    fake_qb["report_as"][requested] = r"C:\Books\Client C.qbw"
    with pytest.raises(ValueError):
        session.open_company_file(requested)

    assert session.company_file == ""
