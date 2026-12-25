from __future__ import annotations

import pathlib
import queue
import runpy
import tempfile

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



def test_contention_timeout_cleans_up_workers_and_queue():
    class Worker:
        def __init__(self):
            self.started = False
            self.terminated = False
            self.joined = False
            self.exitcode = None

        def start(self):
            self.started = True

        def is_alive(self):
            return self.started and not self.terminated

        def terminate(self):
            self.terminated = True
            self.exitcode = -15

        def join(self, timeout=None):
            self.joined = True

    class StartEvent:
        was_set = False

        def set(self):
            self.was_set = True

    class ResultQueue:
        closed = False
        joined = False

        def get(self, timeout=None):
            raise queue.Empty

        def close(self):
            self.closed = True

        def join_thread(self):
            self.joined = True

    worker = Worker()
    start = StartEvent()
    results = ResultQueue()

    try:
        PROBE["_run_contenders"]([worker], start, results, timeout=0.01)
    except queue.Empty:
        pass
    else:
        raise AssertionError("expected the simulated result timeout")

    assert start.was_set
    assert worker.terminated
    assert worker.joined
    assert results.closed
    assert results.joined
