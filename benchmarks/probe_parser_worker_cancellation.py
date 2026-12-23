#!/usr/bin/env python3
"""Reproduce and validate process-group cleanup after caller interruption.

This is a standalone lifecycle prototype, not an application parser benchmark.
It starts a child that ignores SIGTERM, interrupts the parent's wait, and
verifies that the proposed cleanup kills and reaps the whole worker group.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time


def _kill_and_reap(process: subprocess.Popen[bytes]) -> None:
    """Terminate the isolated process group and reap its leader."""
    if process.poll() is not None:
        return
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
    timer = threading.Timer(0.2, lambda: os.kill(os.getpid(), signal.SIGINT))
    timer.start()
    started = time.monotonic()
    try:
        process.wait()
        raise AssertionError("child unexpectedly exited before interruption")
    except KeyboardInterrupt:
        _kill_and_reap(process)
    finally:
        timer.cancel()
        timer.join()

    elapsed = time.monotonic() - started
    if process.poll() is None:
        raise AssertionError("worker process was not reaped")
    if elapsed > 3:
        raise AssertionError(f"cleanup exceeded 3 seconds: {elapsed:.3f}s")
    print(
        "PASS: caller interruption killed and reaped worker "
        f"(pid={process.pid}, returncode={process.returncode}, "
        f"cleanup={elapsed:.3f}s)"
    )


if __name__ == "__main__":
    run_interruption_probe()
