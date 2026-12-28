"""Run the research-only FTS5 parity probe as part of the test suite."""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


def test_document_search_fts5_parity_probe(monkeypatch, capsys) -> None:
    """Execute the checked-in probe so CI validates its actual assertions."""
    repository_root = Path(__file__).resolve().parents[1]
    probe_path = repository_root / "benchmarks" / "probe_document_search_fts5_parity.py"
    namespace = runpy.run_path(str(probe_path))

    monkeypatch.setattr(sys, "argv", [str(probe_path)])
    namespace["main"]()

    report = json.loads(capsys.readouterr().out)
    assert report["probe"] == "actual-DocumentStore.search-vs-ephemeral-FTS5"
    assert report["all_parity_assertions_passed"] is True
    assert report["query_count"] == 17
    assert report["limit_count"] == 4
    assert report["comparisons"] == 68
