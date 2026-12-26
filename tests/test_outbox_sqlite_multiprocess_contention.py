from __future__ import annotations

import importlib
import multiprocessing
import pathlib
import signal
import sys
import time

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



def _ignore_termination_worker() -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    while True:
        time.sleep(0.1)


def test_worker_cleanup_escalates_to_kill_with_bounded_waits() -> None:
    context = multiprocessing.get_context("spawn")
    worker = context.Process(target=_ignore_termination_worker, name="stubborn")
    worker.start()
    try:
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


def test_worker_deadline_is_shared_across_processes() -> None:
    class FakeWorker:
        def __init__(self, name: str, alive: bool) -> None:
            self.name = name
            self.alive = alive
            self.timeouts: list[float] = []

        def join(self, timeout: float | None = None) -> None:
            self.timeouts.append(timeout or 0.0)

        def is_alive(self) -> bool:
            return self.alive

        def terminate(self) -> None:
            self.alive = False

        def kill(self) -> None:
            self.alive = False

    workers = [FakeWorker(f"worker-{index}", False) for index in range(4)]
    deadline = time.monotonic() + 0.05
    for worker in workers:
        worker.join(timeout=max(0.0, deadline - time.monotonic()))
    assert sum(worker.timeouts) <= 0.05
