from __future__ import annotations

import pathlib
import runpy

import pytest

PROBE = runpy.run_path(
    str(
        pathlib.Path(__file__).parents[1]
        / "benchmarks"
        / "probe_outbox_sqlite_batch_claim.py"
    )
)


@pytest.mark.parametrize(
    ("operation_count", "batch_size", "expected_transactions"),
    [(1, 1, 1), (17, 1, 17), (17, 8, 3), (17, 32, 1), (257, 128, 3)],
)
def test_batch_claim_is_complete_unique_and_transaction_bounded(
    operation_count, batch_size, expected_transactions
):
    result = PROBE["run_scenario"](operation_count, batch_size)
    assert result["claimed_count"] == operation_count
    assert result["transaction_count"] == expected_transactions
    assert result["remaining_pending"] == 0
    assert result["empty_polls"] == 1


@pytest.mark.parametrize(
    ("operation_count", "batch_size"),
    [(0, 1), (100_001, 1), (1, 0), (1, 257)],
)
def test_batch_claim_rejects_out_of_range_work(operation_count, batch_size):
    with pytest.raises(ValueError):
        PROBE["run_scenario"](operation_count, batch_size)
