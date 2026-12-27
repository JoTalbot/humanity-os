"""Research-only SQLite model for strict audit-generation admission gating.

The model intentionally increments the audited generation for each ordinary
reservation. It demonstrates the liveness cost of requiring exact generation
equality without a separately verified incremental-write contract.
"""
from __future__ import annotations

import argparse
import pathlib
import sqlite3
import tempfile
from contextlib import closing
from typing import Any

MAX_SQLITE_INTEGER = (1 << 63) - 1
SCHEMA = """
CREATE TABLE ledger_generation (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation INTEGER NOT NULL CHECK (generation >= 0)
);
INSERT INTO ledger_generation VALUES (1, 0);
CREATE TABLE reservation (
    id INTEGER PRIMARY KEY,
    amount INTEGER NOT NULL CHECK (amount > 0)
);
CREATE TABLE shadow_usage (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    total INTEGER NOT NULL CHECK (total >= 0)
);
INSERT INTO shadow_usage VALUES (1, 0);
CREATE TABLE audit_watermark (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    audited_generation INTEGER NOT NULL CHECK (audited_generation >= 0),
    audited_at INTEGER NOT NULL CHECK (audited_at >= 0),
    audited_total INTEGER NOT NULL CHECK (audited_total >= 0)
);
"""


class AuditUnavailable(RuntimeError):
    """Admission cannot prove that the current ledger generation was audited."""


def _validate_clock(now: int) -> None:
    if type(now) is not int or not 0 <= now <= MAX_SQLITE_INTEGER:
        raise ValueError("invalid_now")


def _connect(path: str | pathlib.Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path), timeout=5.0)
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(path: str | pathlib.Path) -> None:
    with closing(_connect(path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)


def full_audit(path: str | pathlib.Path, *, now: int) -> dict[str, int]:
    """Reconcile reservation rows and shadow total under one writer lock."""
    _validate_clock(now)
    with closing(_connect(path)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            generation = int(connection.execute(
                "SELECT generation FROM ledger_generation WHERE singleton = 1"
            ).fetchone()[0])
            actual_total = int(connection.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM reservation"
            ).fetchone()[0])
            shadow_total = int(connection.execute(
                "SELECT total FROM shadow_usage WHERE singleton = 1"
            ).fetchone()[0])
            if actual_total != shadow_total:
                raise AuditUnavailable("ledger_total_mismatch")
            connection.execute(
                "INSERT INTO audit_watermark VALUES (1, ?, ?, ?) "
                "ON CONFLICT(singleton) DO UPDATE SET "
                "audited_generation=excluded.audited_generation, "
                "audited_at=excluded.audited_at, audited_total=excluded.audited_total",
                (generation, now, actual_total),
            )
            connection.commit()
            return {
                "generation": generation,
                "audited_at": now,
                "audited_total": actual_total,
            }
        except Exception:
            connection.rollback()
            raise


def admit(
    path: str | pathlib.Path,
    *,
    amount: int,
    now: int,
    max_age_seconds: int,
) -> int:
    """Check audit evidence and create one reservation in the same transaction."""
    _validate_clock(now)
    if type(amount) is not int or not 0 < amount <= MAX_SQLITE_INTEGER:
        raise ValueError("invalid_amount")
    if (
        type(max_age_seconds) is not int
        or not 1 <= max_age_seconds <= MAX_SQLITE_INTEGER
    ):
        raise ValueError("invalid_max_age")
    with closing(_connect(path)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            generation = int(connection.execute(
                "SELECT generation FROM ledger_generation WHERE singleton = 1"
            ).fetchone()[0])
            row = connection.execute(
                "SELECT audited_generation, audited_at FROM audit_watermark "
                "WHERE singleton = 1"
            ).fetchone()
            if row is None:
                raise AuditUnavailable("audit_never_succeeded")
            audited_generation, audited_at = map(int, row)
            if audited_generation != generation:
                raise AuditUnavailable("audit_generation_changed")
            age = now - audited_at
            if age < 0:
                raise AuditUnavailable("audit_clock_regression")
            if age > max_age_seconds:
                raise AuditUnavailable("audit_stale")

            shadow_total = int(connection.execute(
                "SELECT total FROM shadow_usage WHERE singleton = 1"
            ).fetchone()[0])
            if generation >= MAX_SQLITE_INTEGER or shadow_total > MAX_SQLITE_INTEGER - amount:
                raise AuditUnavailable("ledger_capacity_exceeded")

            connection.execute("INSERT INTO reservation(amount) VALUES (?)", (amount,))
            connection.execute(
                "UPDATE shadow_usage SET total = total + ? WHERE singleton = 1",
                (amount,),
            )
            connection.execute(
                "UPDATE ledger_generation SET generation = generation + 1 "
                "WHERE singleton = 1"
            )
            new_generation = generation + 1
            connection.commit()
            return new_generation
        except Exception:
            connection.rollback()
            raise


def inspect(path: str | pathlib.Path) -> dict[str, int | None]:
    with closing(_connect(path)) as connection:
        generation = int(connection.execute(
            "SELECT generation FROM ledger_generation WHERE singleton = 1"
        ).fetchone()[0])
        reservation_count = int(connection.execute(
            "SELECT COUNT(*) FROM reservation"
        ).fetchone()[0])
        watermark = connection.execute(
            "SELECT audited_generation FROM audit_watermark WHERE singleton = 1"
        ).fetchone()
        return {
            "generation": generation,
            "reservation_count": reservation_count,
            "audited_generation": int(watermark[0]) if watermark else None,
        }


def run_scenario(reservations: int = 3, amount: int = 5) -> dict[str, Any]:
    if type(reservations) is not int or not 1 <= reservations <= 100:
        raise ValueError("invalid_reservations")
    with tempfile.TemporaryDirectory(prefix="audit-write-amplification-") as directory:
        path = pathlib.Path(directory) / "ledger.sqlite"
        initialize(path)
        full_audit(path, now=100)
        admitted = 0
        denials = 0
        now = 101
        for _ in range(reservations):
            try:
                admit(path, amount=amount, now=now, max_age_seconds=60)
                admitted += 1
            except AuditUnavailable as error:
                if str(error) != "audit_generation_changed":
                    raise
                denials += 1
                full_audit(path, now=now)
                admit(path, amount=amount, now=now, max_age_seconds=60)
                admitted += 1
            now += 1
        return {"requested": reservations, "admitted": admitted, "reaudit_count": denials,
                **inspect(path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reservations", type=int, default=3)
    parser.add_argument("--amount", type=int, default=5)
    args = parser.parse_args()
    try:
        print(run_scenario(args.reservations, args.amount))
    except (OSError, sqlite3.Error, ValueError, AuditUnavailable) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
