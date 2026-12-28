"""Smoke-test the synthetic JSON duplicate-member overhead benchmark."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmarks" / "probe_json_duplicate_member_overhead.mjs"


def test_duplicate_member_overhead_benchmark_emits_machine_readable_results() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")

    completed = subprocess.run(
        ["node", str(BENCHMARK)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=60,
    )
    report = json.loads(completed.stdout)
    assert report["benchmark"] == "synthetic duplicate-member preflight overhead"
    assert report["rounds"] == 9
    assert len(report["results"]) == 4
    for result in report["results"]:
        assert result["utf8_bytes"] > 0
        assert result["native_parse_median_ms"] > 0
        assert result["preflight_plus_parse_median_ms"] > 0
        assert result["overhead_ratio"] > 0
