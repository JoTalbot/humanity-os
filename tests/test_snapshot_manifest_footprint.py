"""Deterministic checks for the snapshot manifest footprint probe."""
import pytest

from benchmarks.probe_snapshot_manifest_footprint import (
    MAX_ID_LENGTH,
    MAX_PROBE_ESTIMATED_BYTES,
    MAX_ROWS,
    build_ids,
    measure_heap,
    serialized_manifest_bytes,
    shallow_manifest_bytes,
)


def test_build_ids_are_unique_and_have_the_requested_width():
    ids = build_ids(100, 36)
    assert len(ids) == 100
    assert len(set(ids)) == 100
    assert {len(item) for item in ids} == {36}


@pytest.mark.parametrize(
    ("rows", "id_length", "reason"),
    [
        (0, 36, "rows_out_of_range"),
        (MAX_ROWS + 1, 36, "rows_out_of_range"),
        (True, 36, "rows_out_of_range"),
        (10, 0, "id_length_out_of_range"),
        (10, MAX_ID_LENGTH + 1, "id_length_out_of_range"),
        (100, 2, "id_length_too_small"),
    ],
)
def test_build_ids_rejects_invalid_bounds(rows, id_length, reason):
    with pytest.raises(ValueError, match=reason):
        build_ids(rows, id_length)


def test_shallow_heap_and_serialized_sizes_scale_with_row_count():
    small = build_ids(100, 36)
    large = build_ids(200, 36)
    assert serialized_manifest_bytes(large) > serialized_manifest_bytes(small)
    assert shallow_manifest_bytes(large) > shallow_manifest_bytes(small)


def test_measure_heap_reports_separate_per_manifest_and_total_storage():
    result = measure_heap(100, 3, 36)
    assert result["tracemalloc_current_delta_bytes"] > 0
    assert result["tracemalloc_peak_delta_bytes"] >= result["tracemalloc_current_delta_bytes"]
    assert result["serialized_bytes_all_manifests"] == (
        3 * result["serialized_bytes_per_manifest"]
    )


@pytest.mark.parametrize(
    ("rows", "active_snapshots", "id_length", "reason"),
    [
        (0, 1, 36, "rows_out_of_range"),
        (10, 1, 257, "id_length_out_of_range"),
        (10, 0, 36, "active_snapshots_out_of_range"),
        (10, 1001, 36, "active_snapshots_out_of_range"),
        (10, True, 36, "active_snapshots_out_of_range"),
    ],
)
def test_measure_heap_rejects_invalid_dimensions(rows, active_snapshots, id_length, reason):
    with pytest.raises(ValueError, match=reason):
        measure_heap(rows, active_snapshots, id_length)


@pytest.mark.parametrize("active_snapshots", [0, 1001, True])
def test_measure_heap_rejects_invalid_active_snapshot_count(active_snapshots):
    with pytest.raises(ValueError, match="active_snapshots_out_of_range"):
        measure_heap(10, active_snapshots, 36)


def test_measure_heap_rejects_excessive_synthetic_allocation():
    with pytest.raises(ValueError, match="probe_allocation_budget_exceeded"):
        measure_heap(10_000, 100, 256)


def test_probe_allocation_budget_is_explicitly_bounded():
    assert MAX_PROBE_ESTIMATED_BYTES == 128 * 1024 * 1024
