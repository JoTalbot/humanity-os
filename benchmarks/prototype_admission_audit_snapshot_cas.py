"""Research prototype: optimistic snapshot audit with generation compare-and-set.

Unlike holding BEGIN IMMEDIATE for the entire scan, this model scans a stable
WAL snapshot in a read transaction, then briefly obtains the writer lock and
publishes evidence only if the generation is unchanged.
"""
from __future__ import annotations

import argparse
import pathlib
import sqlite3
import tempfile
from collections.abc import Callable
from typing import Any

MAX_SQLITE_INTEGER = (1 << 63) - 1
SCHEMA = """
CREATE TABLE ledger_generation (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation INTEGER NOT NULL CHECK (generation >= 0)
);
INSERT INTO ledger_generation VALUES (1, 0);
CREATE TABLE ledger_entry (
    id INTEGER PRIMARY KEY,
    primary_value TEXT NOT NULL,
    shadow_value TEXT NOT NULL
);
CREATE TABLE admission_audit (
    singleton INTEGER PRIMARY KEY,
    audited_generation INTEGER NOT NULL,
    audited_at INTEGER NOT NULL,
    audited_rows INTEGER NOT NULL
);
CREATE TABLE admission_probe (
    id INTEGER PRIMARY KEY,
    admitted_generation INTEGER NOT NULL,
    admitted_at INTEGER NOT NULL
);
"""


class AuditUnavailable(RuntimeError):
    """Admission cannot prove the current generation was audited."""


class AuditRetryRequired(RuntimeError):
    """The ledger changed during the scan; discard evidence and retry."""


def connect(path: str | pathlib.Path, timeout_seconds: float = 5.0) -> sqlite3.Connection:
    db = sqlite3.connect(str(path), timeout=timeout_seconds, isolation_level=None)
    db.execute(f"PRAGMA busy_timeout = {int(timeout_seconds * 1000)}")
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize(path: str | pathlib.Path, entries: int = 100) -> None:
    if type(entries) is not int or not 0 <= entries <= 1_000_000:
        raise ValueError("invalid_entries")
    db = connect(path)
    try:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        db.executemany(
            "INSERT INTO ledger_entry(primary_value, shadow_value) VALUES (?, ?)",
            [(f"value-{i}", f"value-{i}") for i in range(entries)],
        )
    finally:
        db.close()


def write_entry(path: str | pathlib.Path, entry_id: int, value: str) -> int:
    if type(entry_id) is not int or entry_id < 1 or not isinstance(value, str):
        raise ValueError("invalid_entry")
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE ledger_entry SET primary_value=?, shadow_value=? WHERE id=?",
            (value, value, entry_id),
        )
        if changed.rowcount != 1:
            db.rollback()
            raise KeyError("entry_not_found")
        db.execute("UPDATE ledger_generation SET generation=generation+1 WHERE singleton=1")
        generation = int(db.execute(
            "SELECT generation FROM ledger_generation WHERE singleton=1"
        ).fetchone()[0])
        db.commit()
        return generation
    except Exception:
        if db.in_transaction:
            db.rollback()
        raise
    finally:
        db.close()


def _validate_now(now: int) -> None:
    if type(now) is not int or not 0 <= now <= MAX_SQLITE_INTEGER:
        raise ValueError("invalid_now")


def _read_generation(db: sqlite3.Connection) -> int:
    """Read the singleton generation, normalizing missing schema/state."""
    try:
        row = db.execute(
            "SELECT generation FROM ledger_generation WHERE singleton=1"
        ).fetchone()
    except sqlite3.OperationalError as error:
        if "no such table: ledger_generation" in str(error):
            raise AuditUnavailable("generation_missing") from error
        raise
    if row is None:
        raise AuditUnavailable("generation_missing")
    generation = row[0]
    if type(generation) is not int or generation < 0:
        raise AuditUnavailable("generation_invalid")
    return generation


def audit_snapshot_then_persist(
    path: str | pathlib.Path,
    *,
    now: int,
    batch_size: int = 256,
    after_snapshot: Callable[[], None] | None = None,
) -> dict[str, int]:
    """Audit one stable snapshot, then CAS-publish only if it is still current.

    after_snapshot is a deterministic research-test seam; production callers
    should leave it unset. All legitimate ledger writers must bump generation
    in the same transaction as their data mutation.
    """
    _validate_now(now)
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("invalid_batch_size")

    reader = connect(path)
    try:
        reader.execute("BEGIN")
        scanned_generation = _read_generation(reader)
        cursor = reader.execute(
            "SELECT id, primary_value, shadow_value FROM ledger_entry ORDER BY id"
        )
        audited_rows = 0
        while batch := cursor.fetchmany(batch_size):
            for row_id, primary, shadow in batch:
                audited_rows += 1
                if primary != shadow:
                    raise AuditUnavailable(f"ledger_mismatch:{int(row_id)}")
        reader.commit()
    except Exception:
        if reader.in_transaction:
            reader.rollback()
        raise
    finally:
        reader.close()

    if after_snapshot is not None:
        after_snapshot()

    writer = connect(path)
    try:
        writer.execute("BEGIN IMMEDIATE")
        current_generation = _read_generation(writer)
        if current_generation != scanned_generation:
            writer.rollback()
            raise AuditRetryRequired("ledger_generation_changed_during_scan")
        writer.execute(
            "INSERT INTO admission_audit VALUES (1, ?, ?, ?) "
            "ON CONFLICT(singleton) DO UPDATE SET "
            "audited_generation=excluded.audited_generation, "
            "audited_at=excluded.audited_at, audited_rows=excluded.audited_rows",
            (scanned_generation, now, audited_rows),
        )
        writer.commit()
        return {
            "generation": scanned_generation,
            "audited_rows": audited_rows,
            "audited_at": now,
        }
    except Exception:
        if writer.in_transaction:
            writer.rollback()
        raise
    finally:
        writer.close()


def admission_probe(
    path: str | pathlib.Path, *, now: int, max_age_seconds: int
) -> int:
    _validate_now(now)
    if type(max_age_seconds) is not int or max_age_seconds < 1:
        raise ValueError("invalid_max_age")
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        generation = _read_generation(db)
        audit_row = db.execute(
            "SELECT audited_generation, audited_at FROM admission_audit WHERE singleton=1"
        ).fetchone()
        if audit_row is None:
            raise AuditUnavailable("audit_never_succeeded")
        audited_generation, audited_at = audit_row
        if generation != audited_generation:
            raise AuditUnavailable("audit_generation_changed")
        age = now - audited_at
        if age < 0:
            raise AuditUnavailable("audit_clock_regression")
        if age > max_age_seconds:
            raise AuditUnavailable("audit_stale")
        db.execute(
            "INSERT INTO admission_probe(admitted_generation, admitted_at) VALUES (?, ?)",
            (generation, now),
        )
        db.commit()
        return generation
    except Exception:
        if db.in_transaction:
            db.rollback()
        raise
    finally:
        db.close()


def run_scenario(entries: int = 10_000, batch_size: int = 256) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="audit-snapshot-cas-") as directory:
        path = pathlib.Path(directory) / "ledger.sqlite"
        initialize(path, entries)
        first = audit_snapshot_then_persist(path, now=100, batch_size=batch_size)
        admitted = admission_probe(path, now=110, max_age_seconds=60)
        mutated = write_entry(path, 1, "changed")
        try:
            admission_probe(path, now=111, max_age_seconds=60)
        except AuditUnavailable as error:
            denial = str(error)
        else:
            raise AssertionError("admission accepted a generation without a matching audit")
        second = audit_snapshot_then_persist(path, now=112, batch_size=batch_size)
        final = admission_probe(path, now=113, max_age_seconds=60)
        return {
            "entries": entries,
            "batch_size": batch_size,
            "audit_generation": first["generation"],
            "admitted_generation": admitted,
            "generation_after_write": mutated,
            "denial_after_write": denial,
            "reaudit_generation": second["generation"],
            "final_admission_generation": final,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entries", type=int, default=10_000)
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args()
    print(run_scenario(args.entries, args.batch_size))


if __name__ == "__main__":
    main()
