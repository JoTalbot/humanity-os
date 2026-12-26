from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

PROBE_PATH = (
    pathlib.Path(__file__).parents[1]
    / "benchmarks"
    / "probe_outbox_sqlite_multiprocess_contention.py"
)
SPEC = importlib.util.spec_from_file_location("outbox_contention_probe", PROBE_PATH)
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PROBE
SPEC.loader.exec_module(PROBE)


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
