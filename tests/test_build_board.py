"""Unit tests for the conflict-free per-agent board compiler."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "build_board.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("build_board", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_collect_round_rows_sorts_descending_and_ignores_headers(tmp_path: Path) -> None:
    module = _load_module()
    (tmp_path / "agent-1.md").write_text(
        "# Agent 1\n"
        "| Round | Task |\n"
        "| --- | --- |\n"
        "| R10 | First task | area | 1 | DONE | b1 | ok | n1 |\n",
        encoding="utf-8",
    )
    (tmp_path / "agent-2.md").write_text(
        "| R100 | Latest task | area | 2 | DONE | b2 | ok | n2 |\n"
        "| R2 | Old task | area | 2 | DONE | b3 | ok | n3 |\n",
        encoding="utf-8",
    )

    rows = module.collect_round_rows(tmp_path)
    assert [row.split("|")[1].strip() for row in rows] == ["R100", "R10", "R2"]

    rendered = module.render_board(rows)
    assert rendered.startswith("| Round | Task |")
    assert "| R100 |" in rendered
