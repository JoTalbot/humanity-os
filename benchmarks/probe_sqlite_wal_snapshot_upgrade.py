"""Probe stale WAL snapshot upgrades and BEGIN IMMEDIATE admission.

Run: python benchmarks/probe_sqlite_wal_snapshot_upgrade.py
Only the Python standard library is required.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path, timeout=0)


def setup_database(path: Path) -> tuple[sqlite3.Connection, sqlite3.Connection]:
    owner = connect(path)
    owner.execute("PRAGMA journal_mode=WAL")
    owner.execute(
        "CREATE TABLE counter (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)"
    )
    owner.execute("INSERT INTO counter VALUES (1, 0)")
    owner.commit()
    return owner, connect(path)


def error_details(error: sqlite3.Error) -> dict[str, int | str | None]:
    return {
        "sqlite_errorcode": getattr(error, "sqlite_errorcode", None),
        "sqlite_errorname": getattr(error, "sqlite_errorname", None),
    }


def stale_snapshot_case() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="sqlite-wal-stale-snapshot-") as directory:
        owner, reader = setup_database(Path(directory) / "probe.sqlite")
        try:
            reader.execute("BEGIN")
            initial_value = reader.execute(
                "SELECT value FROM counter WHERE id = 1"
            ).fetchone()[0]
            owner.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
            owner.commit()

            failure: dict[str, int | str | None] | None = None
            try:
                reader.execute(
                    "UPDATE counter SET value = value + 1 WHERE id = 1"
                )
            except sqlite3.OperationalError as error:
                failure = error_details(error)
                reader.rollback()

            reader.execute("BEGIN")
            refreshed_value = reader.execute(
                "SELECT value FROM counter WHERE id = 1"
            ).fetchone()[0]
            reader.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
            reader.commit()
            final_value = owner.execute(
                "SELECT value FROM counter WHERE id = 1"
            ).fetchone()[0]
            return {
                "initial_snapshot_value": initial_value,
                "value_after_other_commit": refreshed_value,
                "stale_upgrade_error": failure,
                "final_value_after_rollback_and_retry": final_value,
            }
        finally:
            reader.close()
            owner.close()


def immediate_admission_case() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="sqlite-wal-immediate-") as directory:
        owner, contender = setup_database(Path(directory) / "probe.sqlite")
        try:
            owner.execute("BEGIN IMMEDIATE")
            owner_snapshot = owner.execute(
                "SELECT value FROM counter WHERE id = 1"
            ).fetchone()[0]

            admission_error: dict[str, int | str | None] | None = None
            try:
                contender.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                admission_error = error_details(error)

            owner.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
            owner.commit()
            contender.execute("BEGIN IMMEDIATE")
            contender_snapshot = contender.execute(
                "SELECT value FROM counter WHERE id = 1"
            ).fetchone()[0]
            contender.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
            contender.commit()
            final_value = owner.execute(
                "SELECT value FROM counter WHERE id = 1"
            ).fetchone()[0]
            return {
                "first_writer_snapshot_value": owner_snapshot,
                "competing_begin_immediate_error": admission_error,
                "second_writer_snapshot_after_admission": contender_snapshot,
                "final_value": final_value,
            }
        finally:
            contender.close()
            owner.close()


def main() -> None:
    print(
        json.dumps(
            {
                "sqlite_version": sqlite3.sqlite_version,
                "busy_timeout_ms": 0,
                "stale_snapshot_upgrade": stale_snapshot_case(),
                "begin_immediate_admission": immediate_admission_case(),
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
