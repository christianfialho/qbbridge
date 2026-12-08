"""
Tests for the QBBRIDGE_WRITE_ALLOWLIST confinement: when the environment
variable is set (semicolon-separated .qbw paths), every write tool refuses
unless the file QuickBooks actually has open is on that list.

These use a stub session and never reach QuickBooks. Write tools wrap their
QuickBooks call in a try/finally (errors are converted to results only after
the stub is hit), so the stub raises a sentinel that is never handled --
reaching it proves every guard let the call through.

Check order in _check_expected_file: required param -> expected-vs-open match
-> allowlist. Tests that exercise the allowlist pass expected_company_file
equal to the actually-open file so the earlier checks stay green.
"""

import pytest

import qbbridge_mcp.server as server

TEST_FILE = r"C:\Users\qbsvc\Documents\HermesTest\Hermes test company.QBW"
OTHER_FILE = r"C:\Books\Real Client.qbw"


class ReachedQuickBooks(Exception):
    """Raised by the stub when a call would actually hit QuickBooks."""


class StubSession:
    def __init__(self, company_file):
        self.company_file = company_file

    def current_company_file(self):
        return self.company_file

    def _forbidden(self, *args, **kwargs):
        raise ReachedQuickBooks()

    send = _forbidden
    send_single = _forbidden


def _add_vendor(expected):
    """Call qb_add_vendor through its guards; returns its result."""
    fn = getattr(server.qb_add_vendor, "fn", server.qb_add_vendor)
    return fn("Acme", expected_company_file=expected)


def test_write_allowed_when_open_file_is_on_allowlist(monkeypatch):
    monkeypatch.setattr(server, "_session", StubSession(TEST_FILE))
    monkeypatch.setenv("QBBRIDGE_WRITE_ALLOWLIST", TEST_FILE)

    # The checks must pass; the next call hits the stub's sentinel.
    with pytest.raises(ReachedQuickBooks):
        _add_vendor(TEST_FILE)


def test_write_refused_when_open_file_is_off_allowlist(monkeypatch):
    monkeypatch.setattr(server, "_session", StubSession(OTHER_FILE))
    monkeypatch.setenv("QBBRIDGE_WRITE_ALLOWLIST", TEST_FILE)

    with pytest.raises(ValueError, match="QBBRIDGE_WRITE_ALLOWLIST"):
        _add_vendor(OTHER_FILE)


def test_expected_file_mismatch_still_fires_first(monkeypatch):
    monkeypatch.setattr(server, "_session", StubSession(TEST_FILE))
    monkeypatch.setenv("QBBRIDGE_WRITE_ALLOWLIST", TEST_FILE)

    with pytest.raises(ValueError, match="Refusing to proceed"):
        _add_vendor(OTHER_FILE)


def test_no_allowlist_env_keeps_old_behavior(monkeypatch):
    monkeypatch.setattr(server, "_session", StubSession(OTHER_FILE))
    monkeypatch.delenv("QBBRIDGE_WRITE_ALLOWLIST", raising=False)

    with pytest.raises(ReachedQuickBooks):
        _add_vendor(OTHER_FILE)


def test_allowlist_accepts_semicolon_separated_paths(monkeypatch):
    monkeypatch.setattr(server, "_session", StubSession(TEST_FILE))
    monkeypatch.setenv(
        "QBBRIDGE_WRITE_ALLOWLIST",
        r"C:\Other.qbw;" + TEST_FILE + r";C:\Third.qbw",
    )

    with pytest.raises(ReachedQuickBooks):
        _add_vendor(TEST_FILE)


def test_allowlist_ignores_surrounding_whitespace(monkeypatch):
    monkeypatch.setattr(server, "_session", StubSession(TEST_FILE))
    monkeypatch.setenv("QBBRIDGE_WRITE_ALLOWLIST", "  " + TEST_FILE + "  ; ")

    with pytest.raises(ReachedQuickBooks):
        _add_vendor(TEST_FILE)


def test_allowlist_entries_must_match_exactly(monkeypatch):
    # A near-miss path (different directory) must not authorize the write.
    monkeypatch.setattr(server, "_session", StubSession(TEST_FILE))
    monkeypatch.setenv(
        "QBBRIDGE_WRITE_ALLOWLIST",
        r"C:\Users\qbsvc\Documents\HermesTest\copy of Hermes test company.QBW",
    )

    with pytest.raises(ValueError, match="QBBRIDGE_WRITE_ALLOWLIST"):
        _add_vendor(TEST_FILE)
