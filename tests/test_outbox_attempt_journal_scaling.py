"""Tests for the Outbox journal scaling probe's correctness guards."""
from pathlib import Path

import pytest

from benchmarks.probe_outbox_attempt_journal_scaling import percentile, run_size


def test_percentile_uses_nearest_rank():
    assert percentile([0.4, 0.1, 0.3, 0.2], 0.50) == 0.2
    assert percentile([0.4, 0.1, 0.3, 0.2], 0.95) == 0.4


@pytest.mark.parametrize("fraction", [-0.1, 1.1])
def test_percentile_rejects_out_of_range_fraction(fraction):
    with pytest.raises(ValueError, match="percentile_fraction"):
        percentile([1.0], fraction)


def test_probe_validates_history_and_reports_metrics(tmp_path: Path):
    result = run_size(tmp_path / "journal.sqlite", size=3, read_samples=2)
    assert result["retained_attempts_before_probe_append"] == 3
    assert result["read_samples"] == 2
    assert result["history_read_latency_ms_p50"] >= 0
    assert result["history_read_latency_ms_p95"] >= 0
    assert result["next_append_validation_ms"] >= 0
