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
