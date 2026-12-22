"""Focused checks for the multi-process SQLite research probe."""
from __future__ import annotations

import pytest

from benchmarks.prototype_sqlite_multiprocess_soak import percentile, validate_config


def test_percentile_uses_nearest_rank() -> None:
    assert percentile(list(range(1, 31)), 0.95) == 29
    assert percentile(list(range(1, 31)), 0.99) == 30


@pytest.mark.parametrize(
    "kwargs",
    [
        {"readers": 0},
        {"writers": 9},
        {"operations": 0},
        {"hold_ms": 101},
        {"page_size": 1000},
        {"busy_timeout_ms": 0},
        {"timeout_s": 0},
        {"checkpoint_policy": "INVALID"},
    ],
)
def test_config_rejects_out_of_bounds_values(kwargs) -> None:
    config = {
        "readers": 2,
        "writers": 2,
        "operations": 40,
        "hold_ms": 1.0,
        "page_size": 4096,
        "busy_timeout_ms": 5000,
        "timeout_s": 45.0,
        "checkpoint_policy": "PASSIVE",
    }
    config.update(kwargs)
    with pytest.raises(ValueError):
        validate_config(**config)
