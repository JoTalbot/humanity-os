"""Smoke tests for the document pagination index write-cost probe."""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


def test_document_index_write_cost_probe_compares_two_index_shapes(
    monkeypatch, capsys
) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    probe_path = (
        repository_root / "benchmarks" / "probe_document_pagination_index_write_cost.py"
    )
    monkeypatch.setattr(
        sys, "argv", [str(probe_path), "--rows", "1000", "--repetitions", "1"]
    )
    runpy.run_path(str(probe_path), run_name="__main__")
    report = json.loads(capsys.readouterr().out)

    assert report["fixture_rows"] == 1000
    assert report["repetitions"] == 1
    variants = report["variants"]
    assert set(variants) == {"workspace_only", "composite"}
    for variant in variants.values():
        assert variant["rows_inserted"] == 1000
        assert variant["insert_ms"]["p50"] >= 0
        assert variant["database_page_bytes"]["median"] > 0
        assert variant["query_plan"]
    assert variants["workspace_only"]["index_bytes"]["median"] is None or (
        variants["workspace_only"]["index_bytes"]["median"] > 0
    )
