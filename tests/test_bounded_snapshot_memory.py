"""Correctness checks for the synthetic snapshot memory benchmark."""
import tracemalloc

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


def test_memory_probe_preserves_a_tracer_owned_by_its_caller():
    was_tracing = tracemalloc.is_tracing()
    if was_tracing:
        pytest.skip("test requires control of the tracemalloc session")
    tracemalloc.start()
    try:
        result = measure_memory(snapshot_count=1, row_count=10)
        assert tracemalloc.is_tracing()
        assert result["peak_traced_bytes"] is None
        assert result["retained_traced_bytes"] > 0
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize(
    ("snapshot_count", "row_count"),
    [(0, 1), (101, 1), (True, 1), (1, -1), (1, 10_001), (1, True)],
)
def test_memory_probe_rejects_invalid_bounds(snapshot_count, row_count):
    with pytest.raises(ValueError):
        measure_memory(snapshot_count, row_count)
