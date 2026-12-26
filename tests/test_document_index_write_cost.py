"""Smoke tests for the document index write-cost research probe."""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


def test_document_index_write_cost_probe_reports_all_index_shapes(
    monkeypatch, capsys
) -> None:
    root = Path(__file__).resolve().parents[1]
    probe = root / "benchmarks" / "probe_document_index_write_cost.py"
    monkeypatch.setattr(
        sys, "argv", [str(probe), "--rows", "1000", "--repetitions", "2"]
    )
    runpy.run_path(str(probe), run_name="__main__")
    report = json.loads(capsys.readouterr().out)

    assert report["fixture_rows"] == 1000
    assert report["workspace_count"] == 10
    assert report["repetitions"] == 2
    assert [item["variant"] for item in report["variants"]] == [
        "no_secondary_index", "workspace_only", "workspace_created_id"
    ]
    assert all(item["insert_ms"]["p50"] > 0 for item in report["variants"])
    assert all(item["database_bytes"] > 0 for item in report["variants"])
    composite, workspace = report["variants"][2], report["variants"][1]
    if (
        composite["secondary_index_bytes"] is not None
        and workspace["secondary_index_bytes"] is not None
    ):
        assert composite["secondary_index_bytes"] > workspace["secondary_index_bytes"]
