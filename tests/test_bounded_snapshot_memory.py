"""Correctness checks for the synthetic snapshot memory benchmark."""
import pytest

from benchmarks.benchmark_bounded_snapshot_memory import measure_memory


def test_memory_probe_reports_heap_amplification_and_aggregate_rows():
    result = measure_memory(snapshot_count=2, row_count=25)
    assert result["snapshots"] == 2
    assert result["total_rows"] == 50
    assert result["id_payload_bytes"] > 0
    assert result["retained_traced_bytes"] > result["id_payload_bytes"]
    assert result["peak_traced_bytes"] >= result["retained_traced_bytes"]
    assert result["retained_amplification"] > 1.0


@pytest.mark.parametrize(
    ("snapshot_count", "row_count"),
    [(0, 1), (101, 1), (True, 1), (1, -1), (1, 10_001), (1, True)],
)
def test_memory_probe_rejects_invalid_bounds(snapshot_count, row_count):
    with pytest.raises(ValueError):
        measure_memory(snapshot_count, row_count)
