"""Reproduce a WAL stale-snapshot failure and whole-transaction restart."""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

from research_prototypes.sqlite_transaction_restart import (
    run_transaction_with_snapshot_retry,
)


def run_probe() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="sqlite-transaction-restart-") as directory:
        database = Path(directory) / "probe.sqlite"
        writer = sqlite3.connect(database, timeout=0)
        reader = sqlite3.connect(database, timeout=0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE counter (value INTEGER NOT NULL)")
        writer.execute("INSERT INTO counter VALUES (0)")
        writer.commit()
        observed_values: list[int] = []

        def operation(connection: sqlite3.Connection) -> int:
            value = connection.execute("SELECT value FROM counter").fetchone()[0]
            observed_values.append(value)
            if len(observed_values) == 1:
                writer.execute("UPDATE counter SET value = value + 1")
                writer.commit()
            connection.execute("UPDATE counter SET value = value + 1")
            return value + 1

        try:
            result, attempts = run_transaction_with_snapshot_retry(
                reader,
                operation,
                max_attempts=3,
                deadline_seconds=1.0,
                base_delay_seconds=0,
                max_delay_seconds=0,
            )
            return {
                "sqlite_version": sqlite3.sqlite_version,
                "attempts": attempts,
                "retries": attempts - 1,
                "observed_values_by_attempt": observed_values,
                "result_from_committed_attempt": result,
                "final_counter": writer.execute(
                    "SELECT value FROM counter"
                ).fetchone()[0],
            }
        finally:
            if reader.in_transaction:
                reader.rollback()
            if writer.in_transaction:
                writer.rollback()
            reader.close()
            writer.close()


def main() -> None:
    print(json.dumps(run_probe(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
