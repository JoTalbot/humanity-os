"""Smoke tests for the workspace keyset pagination index probe."""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


def test_document_pagination_index_probe_reports_equivalent_query_shapes(
    monkeypatch, capsys
) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    probe_path = repository_root / "benchmarks" / "probe_document_pagination_indexes.py"
    monkeypatch.setattr(
        sys, "argv", [str(probe_path), "--rows", "5000", "--repetitions", "2"]
    )
    runpy.run_path(str(probe_path), run_name="__main__")
    report = json.loads(capsys.readouterr().out)

    assert report["result_equivalence"] is True
    assert report["fixture_rows"] == 5000
    assert report["page_size"] == 30
    assert len(report["variants"]) == 3
    assert {variant["rows_returned"] for variant in report["variants"]} == {30}
    assert all(variant["query_plan"] for variant in report["variants"])
    assert all(
        set(variant["latency_ms"]) == {"p50", "p95", "samples"}
        for variant in report["variants"]
    )
