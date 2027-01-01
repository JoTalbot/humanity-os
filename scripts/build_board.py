"""Compile per-agent coordination rows from docs/board into a sorted ledger."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROUND_ROW_RE = re.compile(r"^\|\s*R(\d+)\s*\|")


def _round_sort_key(row: str) -> tuple[int, str]:
    match = ROUND_ROW_RE.match(row)
    return (int(match.group(1)) if match else -1, row)


def collect_round_rows(board_dir: Path) -> list[str]:
    """Collect Markdown round rows (`| R<id> | ...`) from agent-*.md files."""
    rows: list[str] = []
    if not board_dir.is_dir():
        return rows
    for path in sorted(board_dir.glob("agent-*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if ROUND_ROW_RE.match(stripped):
                rows.append(stripped)
    rows.sort(key=_round_sort_key, reverse=True)
    return rows


def render_board(rows: list[str]) -> str:
    """Render collected round rows into a consolidated Markdown table."""
    header = [
        "| Round | Task | Area | Agent | Status | Branch | Validation | Notes |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    return "\n".join([*header, *rows]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--board-dir",
        type=Path,
        default=Path("docs/board"),
        help="Directory containing per-agent log files (default: docs/board).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional file path to write the rendered ledger (stdout if omitted).",
    )
    args = parser.parse_args(argv)
    rendered = render_board(collect_round_rows(args.board_dir))
    if args.output is not None:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
