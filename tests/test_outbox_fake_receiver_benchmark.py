"""Unit tests for the descriptive fake-receiver benchmark statistics."""
from __future__ import annotations

import pytest

from benchmarks.probe_outbox_fake_receiver import percentile


def test_percentile_uses_nearest_rank_for_small_samples() -> None:
    assert percentile([5.0, 1.0, 4.0, 2.0, 3.0], 0.50) == 3.0
    assert percentile([5.0, 1.0, 4.0, 2.0, 3.0], 0.95) == 5.0


def test_percentile_handles_empty_input_and_endpoints() -> None:
    assert percentile([], 0.95) == 0.0
    assert percentile([3.0, 1.0, 2.0], 0.0) == 1.0
    assert percentile([3.0, 1.0, 2.0], 1.0) == 3.0


@pytest.mark.parametrize("fraction", [-0.01, 1.01])
def test_percentile_rejects_out_of_range_fraction(fraction: float) -> None:
    with pytest.raises(ValueError, match="percentile_fraction_must_be_between_zero_and_one"):
        percentile([1.0, 2.0], fraction)
