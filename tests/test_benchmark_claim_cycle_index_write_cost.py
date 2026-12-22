from __future__ import annotations

import pytest

from benchmarks.benchmark_claim_cycle_index_write_cost import nearest_rank


def test_nearest_rank_p95_uses_ceiling_of_fraction_times_sample_count() -> None:
    assert nearest_rank(list(range(1, 21)), 0.95) == 19


def test_nearest_rank_handles_small_and_full_percentiles() -> None:
    assert nearest_rank([5, 1, 4, 2, 3], 0.50) == 3
    assert nearest_rank([5, 1, 4, 2, 3], 1.0) == 5


def test_nearest_rank_rejects_empty_samples_and_invalid_fraction() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        nearest_rank([], 0.95)
    with pytest.raises(ValueError, match="fraction"):
        nearest_rank([1.0], 0.0)
    with pytest.raises(ValueError, match="fraction"):
        nearest_rank([1.0], 1.01)
