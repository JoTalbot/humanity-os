"""Probe process-group cleanup when a worker leader exits before its child.

Research-only Linux prototype. It does not invoke the production parser.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def _process_is_running(pid: int) -> bool:
    """Return whether a Linux process can still execute (zombies are stopped)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    except FileNotFoundError:
        return False
    # comm is parenthesized and may itself contain spaces or closing parentheses.
    fields_after_comm = stat.rsplit(")", 1)[1].split()
    if not fields_after_comm:
        raise RuntimeError(f"unexpected /proc/{pid}/stat format")
    return fields_after_comm[0] not in {"Z", "X"}


def _kill_and_reap(process: subprocess.Popen[bytes]) -> None:
    """Kill the isolated process group even if its leader has already exited."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def run_interruption_probe() -> None:
    child_code = (
        "import signal,time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "time.sleep(30)"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", child_code],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    time.sleep(0.1)
    started = time.monotonic()
    try:
        raise KeyboardInterrupt("deterministic caller cancellation")
    except KeyboardInterrupt:
        _kill_and_reap(process)
    elapsed = time.monotonic() - started
    if process.poll() is None or elapsed > 3:
        raise AssertionError("interrupted worker was not promptly reaped")
    print(f"PASS: interruption cleanup returncode={process.returncode}, elapsed={elapsed:.3f}s")


def run_exited_leader_probe() -> None:
    """Verify that an exited leader does not make surviving group members invisible."""
    with tempfile.TemporaryDirectory(prefix="parser-group-probe-") as directory:
        pid_file = Path(directory) / "grandchild.pid"
        parent_code = (
            "import pathlib,subprocess,sys,time; "
            "p=subprocess.Popen([sys.executable,'-c',"
            "'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(30)']); "
            f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid)); "
            "time.sleep(0.1)"
        )
        process = subprocess.Popen(
            [sys.executable, "-c", parent_code],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        deadline = time.monotonic() + 3
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        if not pid_file.exists():
            _kill_and_reap(process)
            raise AssertionError("grandchild did not start")
        grandchild_pid = int(pid_file.read_text())
        process.wait(timeout=3)  # leader exits; grandchild remains in its process group

        _kill_and_reap(process)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if not _process_is_running(grandchild_pid):
                break
            time.sleep(0.02)
        else:
            raise AssertionError("grandchild survived process-group cleanup")
        print("PASS: process-group cleanup killed descendant after leader exit")


if __name__ == "__main__":
    if sys.platform != "linux":
        raise SystemExit("This process-group probe requires Linux")
    run_interruption_probe()
    run_exited_leader_probe()
