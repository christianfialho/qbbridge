"""
Tests for the cross-process lock in lock.py and its wiring in server.py.

Pure Python -- the lock is just a file, so no QuickBooks or win32com needed.
Liveness tests use real pids: os.getpid() for a live holder, and the pid of
a short-lived subprocess for a dead one.
"""

import os
import subprocess
import sys
import json

import pytest

from qbbridge_mcp import lock


@pytest.fixture
def lockdir(tmp_path, monkeypatch):
    monkeypatch.setattr(lock, "_lock_dir", tmp_path)
    return tmp_path


def _write_lock(path, pid, company_file="C:\\Books\\Other.qbw"):
    path.mkdir(parents=True, exist_ok=True)
    (path / lock.LOCK_FILENAME).write_text(json.dumps({
        "pid": pid,
        "started": "2026-12-11T00:00:00+00:00",
        "company_file": company_file,
    }), encoding="utf-8")


def _other_live_pid():
    """A pid that is alive but NOT this process: a sleeping subprocess."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    return p.pid


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


# --- lock.py core ----------------------------------------------------------

def test_acquire_creates_lock_file_and_release_removes_it(lockdir):
    lock.acquire_lock(company_file="C:\\Books\\A.qbw")
    assert (lockdir / lock.LOCK_FILENAME).exists()
    lock.release_lock()
    assert not (lockdir / lock.LOCK_FILENAME).exists()


def test_acquire_records_pid_and_company_file(lockdir):
    lock.acquire_lock(company_file="C:\\Books\\A.qbw")
    info = json.loads((lockdir / lock.LOCK_FILENAME).read_text(encoding="utf-8"))
    assert info["pid"] == os.getpid()
    assert info["company_file"] == "C:\\Books\\A.qbw"
    lock.release_lock()


def test_acquire_refuses_while_a_live_process_holds_it(lockdir):
    pid = _other_live_pid()
    try:
        _write_lock(lockdir, pid=pid)
        with pytest.raises(lock.LockBusyError) as exc:
            lock.acquire_lock(company_file="C:\\Books\\A.qbw")
        assert exc.value.holder_pid == pid
    finally:
        pass



def test_stale_lock_from_dead_holder_is_reclaimed(lockdir):
    _write_lock(lockdir, pid=_dead_pid())
    lock.acquire_lock(company_file="C:\\Books\\A.qbw")
    info = json.loads((lockdir / lock.LOCK_FILENAME).read_text(encoding="utf-8"))
    assert info["pid"] == os.getpid()


def test_reacquire_by_same_process_succeeds_and_updates_file(lockdir):
    # Opening a second company file in the same session must not deadlock
    # against the lock this process already holds.
    lock.acquire_lock(company_file="C:\\Books\\A.qbw")
    lock.acquire_lock(company_file="C:\\Books\\B.qbw")
    info = json.loads((lockdir / lock.LOCK_FILENAME).read_text(encoding="utf-8"))
    assert info["pid"] == os.getpid()
    assert info["company_file"] == "C:\\Books\\B.qbw"
    lock.release_lock()
    assert not (lockdir / lock.LOCK_FILENAME).exists()


def test_assert_held_passes_when_no_lock_file_exists(lockdir):
    lock.assert_lock_held()  # fresh machine / test env: nothing to enforce


def test_assert_held_refuses_when_another_live_process_holds_it(lockdir):
    pid = _other_live_pid()
    try:
        _write_lock(lockdir, pid=pid)
        with pytest.raises(lock.LockBusyError):
            lock.assert_lock_held()
    finally:
        pass


def test_assert_held_passes_when_holder_is_dead(lockdir):
    _write_lock(lockdir, pid=_dead_pid())
    lock.assert_lock_held()


def test_release_leaves_a_foreign_lock_alone(lockdir):
    _write_lock(lockdir, pid=_other_live_pid())
    lock.release_lock()  # our process did NOT acquire it
    assert (lockdir / lock.LOCK_FILENAME).exists()


# --- server wiring ----------------------------------------------------------

class StubSession:
    def __init__(self):
        self.company_file = ""
        self.opened = None

    def open_company_file(self, path):
        self.opened = path
        self.company_file = path
        return path

    def close_company_file(self):
        self.company_file = ""


@pytest.fixture
def server_mod(monkeypatch, lockdir):
    import qbbridge_mcp.server as server
    session = StubSession()
    monkeypatch.setattr(server, "_session", session)
    return server


def test_open_acquires_lock_and_close_releases_it(server_mod, monkeypatch):
    server = server_mod
    server.qb_open_company_file("C:\\Books\\A.qbw")
    assert server._session.company_file == "C:\\Books\\A.qbw"
    assert (lock.Path(lock._lock_dir) / lock.LOCK_FILENAME).exists()
    server.qb_close_company_file()
    assert not (lock.Path(lock._lock_dir) / lock.LOCK_FILENAME).exists()


def test_open_refuses_while_another_live_job_holds_the_lock(server_mod):
    server = server_mod
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        _write_lock(lock.Path(lock._lock_dir), pid=proc.pid)
        with pytest.raises(lock.LockBusyError):
            server.qb_open_company_file("C:\\Books\\A.qbw")
        assert server._session.company_file == ""  # session untouched
        assert server._session.opened is None      # QuickBooks never reached
    finally:
        proc.terminate()


def test_open_failure_releases_the_lock(server_mod, monkeypatch):
    server = server_mod

    def boom(path):
        raise RuntimeError("COM failure")

    server._session.open_company_file = boom
    with pytest.raises(RuntimeError):
        server.qb_open_company_file("C:\\Books\\A.qbw")
    assert not (lock.Path(lock._lock_dir) / lock.LOCK_FILENAME).exists()
