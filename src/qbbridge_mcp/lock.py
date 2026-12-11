"""Cross-process lock enforcing one QuickBooks Desktop job at a time.

The lock is a small JSON file created atomically (exclusive create) in the
runs directory. It is acquired by qb_open_company_file and released by
qb_close_company_file, so it covers a whole job -- one MCP client session's
work against QuickBooks -- not just a single tool call.

Stale locks: if the holder process no longer exists, the lock is treated as
abandoned and reclaimed automatically. Liveness is probed with
OpenProcess(..., PROCESS_QUERY_LIMITED_INFORMATION) on Windows -- never
os.kill(pid, 0), which on Windows terminates the target process.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

LOCK_FILENAME = "qbbridge.lock"


def _default_lock_dir():
    return (
        os.environ.get("QBBRIDGE_LOCK_DIR")
        or os.environ.get("QBBRIDGE_RUNS_DIR")
        or "./qbbridge_runs"
    )


_lock_dir = Path(_default_lock_dir())


def set_lock_dir(d):
    """Tests point this at a tmp_path so runs never touch real lock state."""
    global _lock_dir
    _lock_dir = Path(d)


def lock_path():
    return Path(_lock_dir) / LOCK_FILENAME


class LockBusyError(ValueError):
    """Raised when another live QuickBooks job holds the lock.

    Subclasses ValueError so existing ValueError-based error handling and
    tests treat it uniformly. Carries the holder's details for the
    park-and-resume logic callers may build later (proposal only, not built).
    """

    def __init__(self, holder_pid, started, company_file):
        self.holder_pid = holder_pid
        self.started = started
        self.company_file = company_file
        super().__init__(
            "Another QuickBooks Desktop job is running (pid %s, started %s, file \"%s\"). "
            "Only one QuickBooks Desktop job may run at a time; wait for it to "
            "finish (qb_close_company_file) before opening a company file."
            % (holder_pid, started, company_file)
        )


def _pid_alive(pid):
    """True if pid belongs to a live process. On Windows this uses
    OpenProcess with PROCESS_QUERY_LIMITED_INFORMATION: a valid handle or
    ERROR_ACCESS_DENIED both mean the process exists; ERROR_INVALID_PARAMETER
    means it does not. os.kill(pid, 0) is deliberately not used on Windows --
    there it calls TerminateProcess and would kill the lock holder."""
    if pid is None or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        ERROR_ACCESS_DENIED = 5
        ERROR_INVALID_PARAMETER = 87
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            kernel32.CloseHandle(handle)
            return True
        err = kernel32.GetLastError()
        if err == ERROR_ACCESS_DENIED:
            return True
        if err == ERROR_INVALID_PARAMETER:
            return False
        # Unexpected error: assume alive rather than kill a job mid-run.
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class _ProcessLock:
    """One lock per machine. All state lives in the lock file itself, so it
    works across separate MCP server processes."""

    def _read(self):
        try:
            with open(lock_path(), "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except (ValueError, OSError):
            # Corrupt lock file: cannot trust the pid in it. Returning {}
            # makes the caller break the lock rather than wedge every
            # future job behind a file nobody can read.
            return {}

    def _write(self, company_file):
        os.makedirs(str(_lock_dir), exist_ok=True)
        fd = os.open(str(lock_path()), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, json.dumps({
                "pid": os.getpid(),
                "started": datetime.now(timezone.utc).isoformat(),
                "company_file": company_file,
            }).encode("utf-8"))
        finally:
            os.close(fd)

    def acquire(self, company_file=""):
        """Take the lock. Raises LockBusyError if another live process holds
        it. A lock whose holder is gone is removed and re-acquired."""
        for _attempt in range(3):
            try:
                self._write(company_file)
                return
            except FileExistsError:
                pass
            info = self._read()
            if info is None:
                # Raced away between the failed create and the read; retry.
                continue
            if info.get("pid") == os.getpid():
                # We already hold the lock (e.g. opening a second company
                # file in the same session): break our own file and re-take
                # it with the new company file recorded.
                try:
                    os.remove(str(lock_path()))
                except FileNotFoundError:
                    pass
                continue
            if _pid_alive(info.get("pid")):
                raise LockBusyError(
                    info.get("pid"), info.get("started"), info.get("company_file", "")
                )
            try:
                os.remove(str(lock_path()))
            except FileNotFoundError:
                pass
        # One last clean attempt so a delete race doesn't fail the call.
        try:
            self._write(company_file)
        except FileExistsError:
            info = self._read() or {}
            raise LockBusyError(
                info.get("pid"), info.get("started"), info.get("company_file", "")
            )

    def release(self):
        """Remove the lock if this process holds it; leave it alone otherwise."""
        info = self._read()
        if info is not None and info.get("pid") == os.getpid():
            try:
                os.remove(str(lock_path()))
            except FileNotFoundError:
                pass

    def assert_held(self):
        """Refuse if some OTHER live process holds the lock. When no lock
        file exists (fresh machine, tests) this passes; when we hold it, or
        the holder is dead, it passes. A stale lock left by a crashed job is
        left in place for acquire() to reclaim -- only one process tries to
        clean up at a time."""
        info = self._read()
        if info is None or info.get("pid") == os.getpid():
            return
        if _pid_alive(info.get("pid")):
            raise LockBusyError(
                info.get("pid"), info.get("started"), info.get("company_file", "")
            )


def acquire_lock(company_file=""):
    _lock.acquire(company_file)


def release_lock():
    _lock.release()


def assert_lock_held():
    _lock.assert_held()


_lock = _ProcessLock()
