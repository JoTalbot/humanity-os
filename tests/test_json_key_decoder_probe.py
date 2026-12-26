"""Smoke-test the duplicate-key decoder research benchmark."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmarks" / "probe_json_key_decoder.mjs"


def test_json_key_decoder_probe_reports_correctness_and_comparison_metrics() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    completed = subprocess.run(
        ["node", str(BENCHMARK), "--smoke"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    report = json.loads(completed.stdout)
    assert report["benchmark"] == "synthetic JSON duplicate-key decoder comparison"
    assert report["correctness_fixtures"] == "passed"
    assert report["decoder_scope"] == "object member names only"
    assert report["differential_string_tokens"] == 2056
    assert report["scalar_token_fixtures"] == 14
    assert report["max_nesting_depth"] == 128
    assert report["nesting_boundary_fixtures"] == 16
    assert report["duplicate_position_fixtures"] == 0
    assert report["duplicate_rejection_results"] == []
    assert report["rounds"] == 2
    assert len(report["results"]) == 5
    for result in report["results"]:
        assert result["utf8_bytes"] > 0
        assert result["object_member_count"] > 0
        assert result["max_key_utf16_units"] > 0
        assert result["total_key_utf16_units"] >= result["max_key_utf16_units"]
        assert result["native_parse_median_ms"] > 0
        assert result["json_parse_key_preflight_median_ms"] > 0
        assert result["manual_decoder_preflight_median_ms"] > 0
        assert result["manual_vs_reference_speedup"] > 0
        assert result["hybrid_decoder_preflight_median_ms"] > 0
        assert result["hybrid_vs_reference_speedup"] > 0


def test_json_key_decoder_probe_lists_default_stress_workloads() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    completed = subprocess.run(
        ["node", str(BENCHMARK), "--list-workloads"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    inventory = json.loads(completed.stdout)
    assert inventory["duplicate_position_fixtures"] == 8
    workloads = inventory["workloads"]
    by_name = {workload["name"]: workload for workload in workloads}
    assert set(by_name) == {
        "flat-100",
        "flat-1000",
        "flat-10000",
        "escaped-flat-1000",
        "nested-32",
        "wide-50000",
        "long-prefix-1000",
        "duplicate-early-50000",
        "duplicate-late-50000",
    }
    assert by_name["wide-50000"]["object_member_count"] == 50_000
    assert by_name["long-prefix-1000"]["object_member_count"] == 1_000
    assert by_name["long-prefix-1000"]["max_key_utf16_units"] == 265
    assert by_name["long-prefix-1000"]["total_key_utf16_units"] > 265_000
    for name, position in (
        ("duplicate-early-50000", "early"),
        ("duplicate-late-50000", "late"),
    ):
        assert by_name[name]["object_member_count"] == 50_000
        assert by_name[name]["expected_duplicate"] is True
        assert by_name[name]["duplicate_position"] == position


def test_json_key_decoder_memory_probe_uses_isolated_process_trials() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    completed = subprocess.run(
        ["node", "--expose-gc", str(BENCHMARK), "--memory"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=120,
    )
    report = json.loads(completed.stdout)
    assert report["benchmark"] == "synthetic JSON duplicate-key retained-key isolated-process memory comparison"
    assert report["object_member_count"] == 50_000
    assert report["trials_per_decoder"] == 5
    assert report["processes"] == 15
    assert report["child_timeout_ms"] == 30_000
    assert report["trial_order"] == [
        ["reference", "manual", "hybrid"],
        ["reference", "hybrid", "manual"],
        ["hybrid", "reference", "manual"],
        ["hybrid", "manual", "reference"],
        ["manual", "hybrid", "reference"],
    ]
    assert report["measurement"].startswith("one fresh Node/V8 child process")
    variants = {item["decoder"]: item for item in report["variants"]}
    assert set(variants) == {"reference", "manual", "hybrid"}
    memory_metrics = {
        "baseline_heap_used_bytes",
        "during_scan_heap_used_bytes",
        "heap_used_delta_bytes",
        "baseline_rss_bytes",
        "during_scan_rss_bytes",
        "rss_delta_bytes",
        "post_scan_gc_heap_used_bytes",
        "post_scan_gc_rss_bytes",
    }
    for item in variants.values():
        assert len(item["trials"]) == 5
        assert set(sample["trial"] for sample in item["trials"]) == {1, 2, 3, 4, 5}
        assert set(item["medians"]) == memory_metrics
        for sample in item["trials"]:
            assert memory_metrics <= sample.keys()
            snapshot_metrics = memory_metrics - {"heap_used_delta_bytes", "rss_delta_bytes"}
            for metric in snapshot_metrics:
                assert sample[metric] > 0
            assert (
                sample["heap_used_delta_bytes"]
                == sample["during_scan_heap_used_bytes"] - sample["baseline_heap_used_bytes"]
            )
            assert (
                sample["rss_delta_bytes"]
                == sample["during_scan_rss_bytes"] - sample["baseline_rss_bytes"]
            )
        for metric in memory_metrics:
            values = sorted(sample[metric] for sample in item["trials"])
            assert item["medians"][metric] == values[len(values) // 2]


def test_json_key_decoder_memory_child_timeout_is_enforced() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    completed = subprocess.run(
        ["node", str(BENCHMARK), "--memory-timeout-probe"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    report = json.loads(completed.stdout)
    assert report == {
        "timeout_ms": 25,
        "error_code": "ETIMEDOUT",
        "terminated": True,
    }
