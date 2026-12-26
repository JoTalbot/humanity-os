from __future__ import annotations

import importlib
import pathlib
import sys

import pytest

BENCHMARKS = str(pathlib.Path(__file__).parents[1] / "benchmarks")
if BENCHMARKS not in sys.path:
    sys.path.insert(0, BENCHMARKS)
PROBE = importlib.import_module("probe_outbox_sqlite_multiprocess_claim")


def test_multiprocess_claims_are_complete_unique_and_durable():
    result = PROBE.run_scenario(
        operation_count=96,
        worker_count=3,
        batch_size=8,
        journal_mode="WAL",
        busy_timeout_ms=5_000,
    )
    assert result["claimed_count"] == 96
    assert result["durable_claims"] == 96
    assert result["remaining_pending"] == 0
    assert result["transaction_count"] >= result["expected_min_transactions"]
    assert len(result["worker_claim_counts"]) == 3
    assert result["empty_polls"] == 3


@pytest.mark.parametrize(
    "kwargs",
    [
        {"operation_count": 0},
        {"operation_count": 20_001},
        {"worker_count": 0},
        {"worker_count": 17},
        {"batch_size": 0},
        {"batch_size": 257},
        {"journal_mode": "OFF"},
        {"busy_timeout_ms": 99},
    ],
)
def test_multiprocess_probe_rejects_out_of_range_inputs(kwargs):
    with pytest.raises(ValueError):
        PROBE.run_scenario(**kwargs)



def test_partial_process_start_failure_cleans_up_started_children(monkeypatch, tmp_path):
    class FakeQueue:
        closed = False

        def close(self):
            self.closed = True

    class FakeProcess:
        def __init__(self, fail_start=False):
            self.fail_start = fail_start
            self.alive = True
            self.join_calls = 0
            self.terminated = False
            self.exitcode = 0

        def start(self):
            if self.fail_start:
                raise OSError("simulated process-start failure")

        def join(self, timeout=None):
            self.join_calls += 1

        def is_alive(self):
            return self.alive

        def terminate(self):
            self.terminated = True
            self.alive = False

    class FakeContext:
        def __init__(self):
            self.queue = FakeQueue()
            self.processes = [FakeProcess(), FakeProcess(fail_start=True)]
            self.next_process = 0

        def Queue(self):
            return self.queue

        def Barrier(self, parties):
            return object()

        def Process(self, target, args):
            process = self.processes[self.next_process]
            self.next_process += 1
            return process

    context = FakeContext()
    monkeypatch.setattr(PROBE.multiprocessing, "get_context", lambda method: context)

    with pytest.raises(OSError, match="simulated process-start failure"):
        PROBE.run_scenario(
            operation_count=1,
            worker_count=2,
            batch_size=1,
            journal_mode="WAL",
            busy_timeout_ms=5_000,
        )

    first = context.processes[0]
    assert first.terminated
    assert first.join_calls == 2
    assert context.queue.closed
