from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "model_asgi_upload_concurrency_budget.py"
)
SPEC = importlib.util.spec_from_file_location("asgi_upload_concurrency_budget", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_concurrent_budget_sums_per_upload_peaks_for_heterogeneous_sizes():
    result = MODULE.estimate_concurrent_payload_budget(
        [10 * 1024 * 1024, 5 * 1024 * 1024, 1],
        64 * 1024,
    )
    expected = sum(
        2 * size + 2 * (4 * ((size + 2) // 3))
        for size in [10 * 1024 * 1024, 5 * 1024 * 1024, 1]
    )
    assert result["concurrent_uploads"] == 3
    assert result["aggregate_source_bytes"] == 15 * 1024 * 1024 + 1
    assert result["conservative_aggregate_peak_payload_bytes"] == expected
    assert [item["chunk_count_if_chunks_at_most_assumed_max"] for item in result["uploads"]] == [160, 80, 1]


def test_concurrent_budget_is_linear_for_identical_uploads():
    one = MODULE.estimate_concurrent_payload_budget([1024 * 1024], 65536)
    four = MODULE.estimate_concurrent_payload_budget([1024 * 1024] * 4, 65536)
    assert four["conservative_aggregate_peak_payload_bytes"] == (
        4 * one["conservative_aggregate_peak_payload_bytes"]
    )


@pytest.mark.parametrize(
    "sizes,chunk_bytes",
    [
        ([], 1),
        ([0], 1),
        ([-1], 1),
        ([], 1),
        ([0], 1),
        ([-1], 1),
        ([10 * 1024 * 1024 + 1], 65536),
    ],
)
def test_concurrent_budget_rejects_invalid_inputs(sizes, chunk_bytes):
    with pytest.raises(ValueError):
        MODULE.estimate_concurrent_payload_budget(sizes, chunk_bytes)


@pytest.mark.parametrize(
    "sizes,chunk_bytes",
    [
        ("10", 1),
        (b"10", 1),
        (None, 1),
        (1, 1),
        ([True], 1),
        ([1, False], 1),
        ([1], True),
    ],
)
def test_concurrent_budget_rejects_invalid_types(sizes, chunk_bytes):
    with pytest.raises(TypeError):
        MODULE.estimate_concurrent_payload_budget(sizes, chunk_bytes)


def test_partial_final_chunk_count_is_conditional():
    result = MODULE.estimate_concurrent_payload_budget([65_537], 65_536)
    assert result["uploads"][0]["chunk_count_if_chunks_at_most_assumed_max"] == 2
