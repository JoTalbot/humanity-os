"""Probe SQLite online-backup progress under concurrent WAL writers.

Run with: python benchmarks/probe_sqlite_online_backup_writer_churn.py
Uses only the Python standard library and a temporary directory.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from itertools import pairwise
from pathlib import Path
from typing import Any


def run_probe(
    *,
    rows: int = 5_000,
    pages: int = 1,
    writer_commits: int = 3,
    writer_connection: str = "separate",
) -> dict[str, Any]:
    if rows < 1 or pages < 1 or writer_commits < 0:
        raise ValueError("rows/pages must be positive and writer_commits non-negative")
    if writer_connection not in {"same", "separate"}:
        raise ValueError("writer_connection must be 'same' or 'separate'")

    with tempfile.TemporaryDirectory(prefix="sqlite-backup-churn-") as directory:
        root = Path(directory)
        source_path = root / "source.db"
        backup_path = root / "backup.db"

        source = sqlite3.connect(source_path)
        source.execute("PRAGMA journal_mode=WAL")
        source.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        source.executemany(
            "INSERT INTO records(value) VALUES (?)",
            ((f"seed-{index}",) for index in range(rows)),
        )
        source.commit()

        writer = (
            source
            if writer_connection == "same"
            else sqlite3.connect(source_path, timeout=5)
        )
        destination = sqlite3.connect(backup_path)
        progress_samples: list[dict[str, int]] = []
        committed_writes = 0
        next_write_callback = 2

        def on_progress(status: int, remaining: int, total: int) -> None:
            nonlocal committed_writes, next_write_callback
            progress_samples.append(
                {"status": status, "remaining": remaining, "total": total}
            )
            if (
                remaining > 0
                and committed_writes < writer_commits
                and len(progress_samples) >= next_write_callback
            ):
                writer.execute(
                    "INSERT INTO records(value) VALUES (?)",
                    (f"concurrent-{committed_writes}",),
                )
                writer.commit()
                committed_writes += 1
                next_write_callback += 3

        try:
            source.backup(
                destination,
                pages=pages,
                progress=on_progress,
                sleep=0.001,
            )
            destination.commit()
            source_rows = source.execute("SELECT count(*) FROM records").fetchone()[0]
            backup_rows = destination.execute("SELECT count(*) FROM records").fetchone()[0]
            integrity = destination.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            destination.close()
            if writer is not source:
                writer.close()
            source.close()

        remaining_resets = sum(
            current["remaining"] > previous["remaining"]
            for previous, current in pairwise(progress_samples)
        )
        return {
            "sqlite_version": sqlite3.sqlite_version,
            "writer_connection": writer_connection,
            "seed_rows": rows,
            "requested_writer_commits": writer_commits,
            "committed_writer_transactions": committed_writes,
            "progress_callbacks": len(progress_samples),
            "remaining_page_resets": remaining_resets,
            "source_rows_after_backup": source_rows,
            "backup_rows": backup_rows,
            "backup_integrity": integrity,
            "backup_row_count_is_consistent": rows <= backup_rows <= source_rows,
            "backup_contains_all_pre_completion_commits": (
                backup_rows == rows + committed_writes
            ),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=5_000)
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--writer-commits", type=int, default=3)
    parser.add_argument(
        "--writer-connection",
        choices=("same", "separate"),
        default="separate",
        help="write through the backup source handle or a second connection",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            run_probe(
                rows=args.rows,
                pages=args.pages,
                writer_commits=args.writer_commits,
                writer_connection=args.writer_connection,
            ),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
