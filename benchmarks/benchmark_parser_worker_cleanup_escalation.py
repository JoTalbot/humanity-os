"""Probe bounded process-group cleanup when a parser worker has descendants.

Research-only Linux prototype. It does not invoke the production parser.
"""
from __future__ import annotations

import argparse
import os
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path


def _process_is_running(pid: int) -> bool:
    """Return whether a Linux process can still execute; zombies are terminal."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    except FileNotFoundError:
        return False
    fields_after_comm = stat.rsplit(")", 1)[1].split()
    if not fields_after_comm:
        raise RuntimeError(f"unexpected /proc/{pid}/stat format for PID {pid}")
    return fields_after_comm[0] not in {"Z", "X"}


def _terminate_process_group(
    process: subprocess.Popen[str], *, grace_seconds: float
) -> None:
    """Give the group a TERM grace period, then KILL it and reap the leader."""
    deadline = time.monotonic() + grace_seconds
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass

    remaining = deadline - time.monotonic()
    if remaining > 0:
        try:
            process.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            pass
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)

    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=3)


def _run_case(*, leader_exits: bool, grace_seconds: float) -> float:
    child_code = (
        "import signal,time; "
        "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        "time.sleep(30)"
    )
    if leader_exits:
        parent_code = (
            "import subprocess,sys; "
            f"child=subprocess.Popen([sys.executable,'-c',{child_code!r}]); "
            "print(child.pid,flush=True)"
        )
    else:
        parent_code = (
            "import subprocess,sys,time; "
            f"child=subprocess.Popen([sys.executable,'-c',{child_code!r}]); "
            "print(child.pid,flush=True); time.sleep(30)"
        )

    process = subprocess.Popen(
        [sys.executable, "-c", parent_code],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        start_new_session=True,
        close_fds=True,
    )
    child_pid: int | None = None
    try:
        if process.stdout is None:
            raise RuntimeError("probe worker stdout pipe was not created")
        line = process.stdout.readline()
        if not line:
            raise RuntimeError("probe worker did not report its descendant PID")
        child_pid = int(line.strip())
        if leader_exits:
            process.wait(timeout=3)

        started = time.monotonic()
        _terminate_process_group(process, grace_seconds=grace_seconds)
        elapsed = time.monotonic() - started

        deadline = time.monotonic() + 2
        while _process_is_running(child_pid) and time.monotonic() < deadline:
            time.sleep(0.01)
        if _process_is_running(child_pid):
            raise AssertionError(
                f"descendant PID {child_pid} survived process-group cleanup"
            )
        return elapsed
    finally:
        if process.poll() is None:
            _terminate_process_group(process, grace_seconds=grace_seconds)
        if process.stdout is not None:
            process.stdout.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--grace-ms", type=float, default=120.0)
    args = parser.parse_args()
    if sys.platform != "linux":
        raise SystemExit("This process-group probe requires Linux")
    if args.iterations < 1 or args.iterations > 100:
        raise SystemExit("--iterations must be between 1 and 100")
    if not 0 <= args.grace_ms <= 5000:
        raise SystemExit("--grace-ms must be between 0 and 5000")

    grace_seconds = args.grace_ms / 1000
    for leader_exits in (False, True):
        samples = [
            _run_case(leader_exits=leader_exits, grace_seconds=grace_seconds)
            for _ in range(args.iterations)
        ]
        label = (
            "exited leader + live descendant"
            if leader_exits
            else "active leader + descendant"
        )
        milliseconds = [sample * 1000 for sample in samples]
        print(
            f"PASS {label}: iterations={len(samples)} "
            f"median={statistics.median(milliseconds):.2f}ms "
            f"max={max(milliseconds):.2f}ms"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
