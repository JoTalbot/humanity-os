from __future__ import annotations

import importlib
import multiprocessing
import pathlib
import signal
import sys
import time
from typing import Any

import pytest

PROBE_PATH = (
    pathlib.Path(__file__).parents[1]
    / "benchmarks"
    / "probe_outbox_sqlite_multiprocess_contention.py"
)
sys.path.insert(0, str(PROBE_PATH.parent))
PROBE = importlib.import_module("probe_outbox_sqlite_multiprocess_contention")


def test_multiprocess_claims_are_unique_and_durable() -> None:
    result = PROBE.run_scenario(
        operation_count=64,
        worker_count=2,
        batch_size=8,
        journal_mode="WAL",
        busy_timeout_ms=5_000,
    )
    assert result["claimed"] == 64
    assert result["pending"] == 0
    assert result["transactions"] >= 8
    assert result["distinct_claimants"] >= 1
    assert sum(result["per_worker_claims"].values()) == 64


@pytest.mark.parametrize(
    ("operation_count", "worker_count", "batch_size", "expected_min"),
    [(1, 1, 1, 1), (17, 1, 8, 3), (33, 2, 32, 2)],
)
def test_transaction_count_is_bounded_by_claim_batches(
    operation_count: int, worker_count: int, batch_size: int, expected_min: int
) -> None:
    result = PROBE.run_scenario(
        operation_count=operation_count,
        worker_count=worker_count,
        batch_size=batch_size,
        journal_mode="DELETE",
        busy_timeout_ms=5_000,
    )
    assert result["claimed"] == operation_count
    assert result["pending"] == 0
    assert result["transactions"] >= expected_min
    assert result["transactions"] <= operation_count


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"worker_count": 0}, "worker_count"),
        ({"batch_size": 0}, "batch_size"),
        ({"journal_mode": "MEMORY"}, "journal_mode"),
        ({"busy_timeout_ms": 0}, "busy_timeout_ms"),
    ],
)
def test_invalid_scenario_limits_are_rejected(kwargs: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PROBE.run_scenario(operation_count=10, **kwargs)



def _ignore_termination_worker(ready: Any) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    ready.set()
    while True:
        time.sleep(0.1)


def test_worker_cleanup_escalates_to_kill_with_bounded_waits() -> None:
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    worker = context.Process(
        target=_ignore_termination_worker,
        args=(ready,),
        name="stubborn",
    )
    worker.start()
    try:
        assert ready.wait(timeout=5.0)
        survivors = PROBE._terminate_workers_with_escalation(
            [worker],
            termination_grace_seconds=0.1,
            kill_grace_seconds=2.0,
        )
        assert survivors == []
        assert worker.exitcode is not None
    finally:
        if worker.is_alive():
            worker.kill()
            worker.join(timeout=2.0)
        worker.close()


def test_worker_deadline_is_shared_across_processes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [10.0]

    class FakeWorker:
        def __init__(self, name: str) -> None:
            self.name = name
            self.timeouts: list[float] = []

        def join(self, timeout: float | None = None) -> None:
            value = timeout or 0.0
            self.timeouts.append(value)
            now[0] += value

    workers = [FakeWorker(f"worker-{index}") for index in range(4)]
    monkeypatch.setattr(PROBE.time, "monotonic", lambda: now[0])
    PROBE._join_workers_until_deadline(workers, deadline=10.05)
    assert sum(sum(worker.timeouts) for worker in workers) <= 0.0500001
    assert workers[0].timeouts[0] == pytest.approx(0.05)
    assert all(worker.timeouts[0] == 0 for worker in workers[1:])



def test_partial_worker_start_failure_reaps_started_children() -> None:
    class FakeWorker:
        def __init__(self, name: str, fail_start: bool = False) -> None:
            self.name = name
            self.fail_start = fail_start
            self.started = False
            self.alive = False
            self.closed = False

        def start(self) -> None:
            if self.fail_start:
                raise OSError("simulated process start failure")
            self.started = True
            self.alive = True

        def is_alive(self) -> bool:
            return self.alive

        def terminate(self) -> None:
            self.alive = False

        def join(self, timeout: float | None = None) -> None:
            return None

        def kill(self) -> None:
            self.alive = False

        def close(self) -> None:
            self.closed = True

    first = FakeWorker("first")
    second = FakeWorker("second", fail_start=True)
    third = FakeWorker("third")

    with pytest.raises(OSError, match="simulated process start failure"):
        PROBE._start_workers([first, second, third])  # type: ignore[arg-type]

    assert first.started is True
    assert first.alive is False
    assert first.closed is True
    assert second.started is False
    assert second.closed is False
    assert third.started is False
    assert third.closed is False
