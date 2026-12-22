"""
Shared fixtures for the qbbridge test suite.

Every test runs with the lock directory pointed at a throwaway tmp_path, so
the suite is hermetic: no test can see or leave behind a real qbbridge.lock
in the runs directory.
"""

import pytest

from qbbridge_mcp import lock


@pytest.fixture(autouse=True)
def isolated_lock_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(lock, "_lock_dir", tmp_path)
