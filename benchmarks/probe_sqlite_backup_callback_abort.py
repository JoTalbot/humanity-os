"""Probe the destination left when an online-backup progress callback aborts.

Run: python benchmarks/probe_sqlite_backup_callback_abort.py
Uses only the Python standard library and a temporary directory.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any


class BackupCancelled(RuntimeError):
    """Raised by the progress callback to stop an in-flight backup."""


def run_probe(
    *, rows: int = 3_000, payload_bytes: int = 1_024, pages: int = 1
) -> dict[str, Any]:
    if rows < 1 or payload_bytes < 1 or pages < 1:
        raise ValueError("rows, payload_bytes, and pages must be positive")

    with tempfile.TemporaryDirectory(prefix="sqlite-backup-callback-abort-") as directory:
        root = Path(directory)
        source_path = root / "source.db"
        staging_path = root / "incomplete-staging.db"

        source = sqlite3.connect(source_path)
        source.execute("PRAGMA journal_mode=WAL")
        source.execute(
            "CREATE TABLE records (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
        )
        source.executemany(
            "INSERT INTO records(payload) VALUES (?)",
            ((b"x" * payload_bytes,) for _ in range(rows)),
        )
        source.commit()
        source_rows = source.execute("SELECT count(*) FROM records").fetchone()[0]

        destination = sqlite3.connect(staging_path)
        samples: list[dict[str, int]] = []

        def abort_after_first_nonterminal_step(
            status: int, remaining: int, total: int
        ) -> None:
            samples.append(
                {"status": status, "remaining": remaining, "total": total}
            )
            if remaining > 0:
                raise BackupCancelled("cancelled by progress callback")

        cancellation: str | None = None
        try:
            source.backup(
                destination,
                pages=pages,
                progress=abort_after_first_nonterminal_step,
                sleep=0,
            )
        except BackupCancelled as exc:
            cancellation = str(exc)
        finally:
            destination.close()
            source.close()

        inspection = sqlite3.connect(staging_path)
        integrity = inspection.execute("PRAGMA integrity_check").fetchone()[0]
        try:
            staging_rows = inspection.execute(
                "SELECT count(*) FROM records"
            ).fetchone()[0]
            table_present = True
        except sqlite3.Error:
            staging_rows = None
            table_present = False
        inspection.close()

        complete = (
            integrity == "ok"
            and table_present
            and staging_rows == source_rows
        )
        return {
            "sqlite_version": sqlite3.sqlite_version,
            "rows_requested": rows,
            "payload_bytes": payload_bytes,
            "pages_per_step": pages,
            "source_rows": source_rows,
            "progress_samples": samples,
            "callback_exception": cancellation,
            "staging_file_bytes": staging_path.stat().st_size,
            "staging_integrity_check": integrity,
            "staging_records_table_present": table_present,
            "staging_records_rows": staging_rows,
            "staging_is_complete": complete,
            "safe_to_publish_staging": complete and cancellation is None,
        }


def main() -> None:
    print(json.dumps(run_probe(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
