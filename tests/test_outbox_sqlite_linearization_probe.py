from __future__ import annotations

import multiprocessing
import os
import pathlib
import runpy
import signal
import tempfile
import time
from queue import Empty

import pytest

PROBE = runpy.run_path(
    str(pathlib.Path(__file__).parents[1] / "benchmarks" / "probe_outbox_sqlite_linearization.py")
)


def test_sqlite_probe_covers_both_serialized_orders():
    traces = PROBE["run_probe"]()
    assert len(traces) == 2
    assert "revoke -> claim" in traces[0]
    assert "claim -> revoke" in traces[1]


def test_process_race_preserves_linearization_invariant():
    result = PROBE["run_contention"](rounds=3)
    assert result["rounds"] == 3
    assert result["claim_wins"] + result["revoke_wins"] == 3


def test_repeated_revocation_is_idempotent():
    with tempfile.TemporaryDirectory(prefix="outbox-repeat-revoke-") as directory:
        database = pathlib.Path(directory) / "repeat.sqlite"
        PROBE["initialize"](database)
        PROBE["revoke"](database)
        first = PROBE["snapshot"](database)
        PROBE["revoke"](database)
        second = PROBE["snapshot"](database)
    assert second == first
    assert second["revocation_seq"] == 1
    assert second["events"] == ["revoked"]


def test_result_timeout_reaps_every_started_child():
    before = {child.pid for child in multiprocessing.active_children()}
    original_contender = PROBE["_contender"]

    def stalled_contender(database, action, start, results):
        start.wait()
        time.sleep(5)

    PROBE["_contender"] = stalled_contender
    try:
        try:
            PROBE["run_contention"](rounds=1, result_timeout=0.1)
        except Empty:
            pass
        else:
            raise AssertionError("stalled contender did not trigger result timeout")
    finally:
        PROBE["_contender"] = original_contender

    after = {child.pid for child in multiprocessing.active_children()}
    assert after == before


def test_worker_exit_failure_reaps_every_started_child():
    before = {child.pid for child in multiprocessing.active_children()}
    original_contender = PROBE["_contender"]

    def stalled_after_result(database, action, start, results):
        start.wait()
        results.put((action, True))
        time.sleep(5)

    PROBE["_contender"] = stalled_after_result
    try:
        try:
            PROBE["run_contention"](rounds=1, result_timeout=0.1)
        except RuntimeError as error:
            assert "did not exit" in str(error)
        else:
            raise AssertionError("stalled worker did not trigger exit failure")
    finally:
        PROBE["_contender"] = original_contender

    after = {child.pid for child in multiprocessing.active_children()}
    assert after == before


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM signal semantics are POSIX-specific")
def test_sigterm_ignoring_workers_are_killed_and_reaped():
    before = {child.pid for child in multiprocessing.active_children()}
    original_contender = PROBE["_contender"]

    def ignore_terminate(database, action, start, results):
        start.wait()
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        results.put((action, "ready"))
        time.sleep(30)

    PROBE["_contender"] = ignore_terminate
    try:
        with pytest.raises(RuntimeError, match="did not exit"):
            PROBE["run_contention"](rounds=1, result_timeout=0.1)
    finally:
        PROBE["_contender"] = original_contender

    after = {child.pid for child in multiprocessing.active_children()}
    assert after == before
