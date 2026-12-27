"""Research-only SQLite model for generation-bound admission audit evidence.

All legitimate ledger writes advance a generation in the same transaction;
a full audit records the generation it inspected before releasing the writer
lock; admission checks that watermark while holding its own writer lock.
"""
from __future__ import annotations

import argparse
import pathlib
import sqlite3
import tempfile
from typing import Any

MAX_SQLITE_INTEGER = (1 << 63) - 1
SCHEMA = """
CREATE TABLE ledger_generation (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation INTEGER NOT NULL CHECK (generation >= 0)
);
INSERT INTO ledger_generation(singleton, generation) VALUES (1, 0);
CREATE TABLE ledger_entry (
    id INTEGER PRIMARY KEY,
    primary_value TEXT NOT NULL,
    shadow_value TEXT NOT NULL
);
CREATE TABLE admission_audit (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    audited_generation INTEGER NOT NULL CHECK (audited_generation >= 0),
    audited_at INTEGER NOT NULL CHECK (audited_at >= 0),
    audited_rows INTEGER NOT NULL CHECK (audited_rows >= 0)
);
"""


class AuditUnavailable(RuntimeError):
    """Admission cannot prove that the current ledger generation was audited."""


def connect(database: str | pathlib.Path, *, timeout_seconds: float = 5.0) -> sqlite3.Connection:
    connection = sqlite3.connect(str(database), timeout=timeout_seconds)
    connection.execute(f"PRAGMA busy_timeout = {int(timeout_seconds * 1000)}")
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(database: str | pathlib.Path, entries: int = 100) -> None:
    if type(entries) is not int or not 0 <= entries <= 100_000:
        raise ValueError("entries must be an integer in [0, 100000]")
    with connect(database) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT INTO ledger_entry(primary_value, shadow_value) VALUES (?, ?)",
            [(f"value-{index}", f"value-{index}") for index in range(entries)],
        )


def write_entry(database: str | pathlib.Path, entry_id: int, value: str) -> int:
    """Apply a legitimate ledger mutation and advance its generation atomically."""
    if type(entry_id) is not int or entry_id <= 0:
        raise ValueError("invalid_entry_id")
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    with connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            changed = connection.execute(
                "UPDATE ledger_entry SET primary_value = ?, shadow_value = ? WHERE id = ?",
                (value, value, entry_id),
            )
            if changed.rowcount != 1:
                raise KeyError("entry_not_found")
            connection.execute(
                "UPDATE ledger_generation SET generation = generation + 1 WHERE singleton = 1"
            )
            generation = int(connection.execute(
                "SELECT generation FROM ledger_generation WHERE singleton = 1"
            ).fetchone()[0])
            connection.commit()
            return generation
        except Exception:
            connection.rollback()
            raise


def _validate_now(now: int) -> None:
    if type(now) is not int or not 0 <= now <= MAX_SQLITE_INTEGER:
        raise ValueError("invalid_now")


def run_full_audit(database: str | pathlib.Path, *, now: int) -> dict[str, int]:
    """Scan and persist evidence for one immutable generation under one write lock."""
    _validate_now(now)
    with connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            generation = int(connection.execute(
                "SELECT generation FROM ledger_generation WHERE singleton = 1"
            ).fetchone()[0])
            rows = connection.execute(
                "SELECT id, primary_value, shadow_value FROM ledger_entry ORDER BY id"
            ).fetchall()
            mismatches = [int(row[0]) for row in rows if row[1] != row[2]]
            if mismatches:
                raise AuditUnavailable(f"ledger_mismatch:{mismatches[:10]}")
            connection.execute(
                "INSERT INTO admission_audit(singleton, audited_generation, audited_at, audited_rows) "
                "VALUES (1, ?, ?, ?) "
                "ON CONFLICT(singleton) DO UPDATE SET "
                "audited_generation = excluded.audited_generation, "
                "audited_at = excluded.audited_at, audited_rows = excluded.audited_rows",
                (generation, now, len(rows)),
            )
            connection.commit()
            return {"generation": generation, "audited_rows": len(rows), "audited_at": now}
        except Exception:
            connection.rollback()
            raise


def require_fresh_admission(
    connection: sqlite3.Connection, *, now: int, max_age_seconds: int
) -> int:
    """Check freshness inside the caller's BEGIN IMMEDIATE admission transaction."""
    _validate_now(now)
    if type(max_age_seconds) is not int or max_age_seconds < 1:
        raise ValueError("invalid_max_age")
    generation_row = connection.execute(
        "SELECT generation FROM ledger_generation WHERE singleton = 1"
    ).fetchone()
    audit_row = connection.execute(
        "SELECT audited_generation, audited_at FROM admission_audit WHERE singleton = 1"
    ).fetchone()
    if generation_row is None or audit_row is None:
        raise AuditUnavailable("audit_never_succeeded")
    generation = int(generation_row[0])
    audited_generation, audited_at = int(audit_row[0]), int(audit_row[1])
    if audited_generation != generation:
        raise AuditUnavailable("audit_generation_changed")
    age = now - audited_at
    if age < 0:
        raise AuditUnavailable("audit_clock_regression")
    if age > max_age_seconds:
        raise AuditUnavailable("audit_stale")
    return generation


def admission_probe(database: str | pathlib.Path, *, now: int, max_age_seconds: int) -> int:
    """Model the quota write path: freshness check and reservation share one lock."""
    with connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            generation = require_fresh_admission(
                connection, now=now, max_age_seconds=max_age_seconds
            )
            connection.commit()
            return generation
        except Exception:
            connection.rollback()
            raise


def run_scenario(entry_count: int = 1_000, max_age_seconds: int = 60) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="audit-generation-") as directory:
        database = pathlib.Path(directory) / "probe.sqlite"
        initialize(database, entry_count)
        before = run_full_audit(database, now=100)
        first_admission = admission_probe(database, now=110, max_age_seconds=max_age_seconds)
        after_write = write_entry(database, 1, "updated")
        try:
            admission_probe(database, now=111, max_age_seconds=max_age_seconds)
        except AuditUnavailable as error:
            denied = str(error)
        else:
            raise AssertionError("admission unexpectedly accepted an unaudited generation")
        after_reaudit = run_full_audit(database, now=112)
        final_admission = admission_probe(database, now=113, max_age_seconds=max_age_seconds)
        return {
            "entries": entry_count,
            "initial_audit_generation": before["generation"],
            "initial_admission_generation": first_admission,
            "generation_after_write": after_write,
            "denial_after_write": denied,
            "reaudit_generation": after_reaudit["generation"],
            "final_admission_generation": final_admission,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entries", type=int, default=1_000)
    parser.add_argument("--max-age-seconds", type=int, default=60)
    args = parser.parse_args()
    if not 1 <= args.max_age_seconds <= MAX_SQLITE_INTEGER:
        parser.error("--max-age-seconds must be a positive SQLite integer")
    print(run_scenario(args.entries, args.max_age_seconds))


if __name__ == "__main__":
    main()
