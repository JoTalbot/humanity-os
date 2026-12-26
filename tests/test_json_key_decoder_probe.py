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


def test_json_key_decoder_memory_probe_reports_live_set_snapshot() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    completed = subprocess.run(
        ["node", "--expose-gc", str(BENCHMARK), "--memory"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    report = json.loads(completed.stdout)
    assert report["benchmark"] == "synthetic JSON duplicate-key retained-key memory comparison"
    assert report["object_member_count"] == 50_000
    assert report["json_bytes"] > 0
    assert report["measurement"].startswith("sequential same-process snapshots")
    assert report["caveat"].startswith("three sequential same-process snapshots")
    variants = {item["decoder"]: item for item in report["variants"]}
    assert set(variants) == {"reference", "manual", "hybrid"}
    for item in variants.values():
        assert item["object_member_count"] == 50_000
        assert item["during_scan_heap_used_bytes"] > 0
        assert item["during_scan_rss_bytes"] > 0
        assert item["post_scan_gc_heap_used_bytes"] > 0
