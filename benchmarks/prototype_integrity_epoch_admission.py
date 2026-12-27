"""Research-only SQLite integrity-epoch model for quota admission.

Ordinary reservations preserve a checked aggregate invariant transactionally and
therefore do not advance the structural integrity epoch. Administrative
mutations advance the epoch and require a new full audit. This model assumes all
ordinary writes use this API; privileged/direct SQL writes remain out of scope.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


class AuditUnavailable(RuntimeError):
    """Admission lacks current successful audit evidence."""


SCHEMA = """
CREATE TABLE meta (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    integrity_epoch INTEGER NOT NULL CHECK (integrity_epoch >= 0),
    audited_epoch INTEGER,
    audited_at INTEGER
);
INSERT INTO meta VALUES (1, 0, NULL, NULL);
CREATE TABLE reservations (
    reservation_id INTEGER PRIMARY KEY,
    amount INTEGER NOT NULL CHECK (amount > 0),
    state TEXT NOT NULL CHECK (state IN ('held', 'committed', 'released'))
);
CREATE TABLE usage (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    total INTEGER NOT NULL CHECK (total >= 0)
);
INSERT INTO usage VALUES (1, 0);
"""


def _connect(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(str(path), timeout=5.0)
    db.execute("PRAGMA busy_timeout = 5000")
    return db


def initialize(path: str | Path) -> None:
    with closing(_connect(path)) as db:
        db.executescript(SCHEMA)


def _charged_total(db: sqlite3.Connection) -> int:
    return int(db.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM reservations "
        "WHERE state IN ('held', 'committed')"
    ).fetchone()[0])


def audit(path: str | Path, *, now: int) -> int:
    if type(now) is not int or now < 0:
        raise ValueError("invalid_now")
    with closing(_connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            source_total = _charged_total(db)
            aggregate = int(db.execute(
                "SELECT total FROM usage WHERE singleton = 1"
            ).fetchone()[0])
            if source_total != aggregate:
                raise AuditUnavailable("aggregate_mismatch")
            epoch = int(db.execute(
                "SELECT integrity_epoch FROM meta WHERE singleton = 1"
            ).fetchone()[0])
            db.execute(
                "UPDATE meta SET audited_epoch = ?, audited_at = ? "
                "WHERE singleton = 1",
                (epoch, now),
            )
            db.commit()
            return epoch
        except Exception:
            db.rollback()
            raise


def admit(
    path: str | Path, *, amount: int, now: int, max_age_seconds: int, limit: int
) -> int:
    if type(amount) is not int or amount <= 0:
        raise ValueError("invalid_amount")
    if type(now) is not int or now < 0:
        raise ValueError("invalid_now")
    if type(max_age_seconds) is not int or max_age_seconds < 1:
        raise ValueError("invalid_max_age")
    if type(limit) is not int or limit < 0:
        raise ValueError("invalid_limit")
    with closing(_connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            epoch, audited_epoch, audited_at = db.execute(
                "SELECT integrity_epoch, audited_epoch, audited_at FROM meta "
                "WHERE singleton = 1"
            ).fetchone()
            if audited_epoch is None or audited_epoch != epoch:
                raise AuditUnavailable("audit_epoch_changed")
            age = now - int(audited_at)
            if age < 0:
                raise AuditUnavailable("audit_clock_regression")
            if age > max_age_seconds:
                raise AuditUnavailable("audit_stale")
            used = int(db.execute(
                "SELECT total FROM usage WHERE singleton = 1"
            ).fetchone()[0])
            if used + amount > limit:
                raise ValueError("quota_exceeded")
            cursor = db.execute(
                "INSERT INTO reservations(amount, state) VALUES (?, 'held')",
                (amount,),
            )
            db.execute(
                "UPDATE usage SET total = total + ? WHERE singleton = 1",
                (amount,),
            )
            db.commit()
            return int(cursor.lastrowid)
        except Exception:
            db.rollback()
            raise



def admit_verified(
    path: str | Path, *, amount: int, now: int, max_age_seconds: int, limit: int
) -> int:
    """Recompute source usage inside the writer transaction before admission.

    This variant detects a forged/stale derived aggregate before it can be used
    for quota decisions. It is deliberately O(number of reservations) and does
    not defend against a privileged writer coherently rewriting source rows.
    """
    if type(amount) is not int or amount <= 0:
        raise ValueError("invalid_amount")
    if type(now) is not int or now < 0:
        raise ValueError("invalid_now")
    if type(max_age_seconds) is not int or max_age_seconds < 1:
        raise ValueError("invalid_max_age")
    if type(limit) is not int or limit < 0:
        raise ValueError("invalid_limit")
    with closing(_connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            epoch, audited_epoch, audited_at = db.execute(
                "SELECT integrity_epoch, audited_epoch, audited_at FROM meta "
                "WHERE singleton = 1"
            ).fetchone()
            if audited_epoch is None or audited_epoch != epoch:
                raise AuditUnavailable("audit_epoch_changed")
            age = now - int(audited_at)
            if age < 0:
                raise AuditUnavailable("audit_clock_regression")
            if age > max_age_seconds:
                raise AuditUnavailable("audit_stale")
            source_total = _charged_total(db)
            aggregate = int(db.execute(
                "SELECT total FROM usage WHERE singleton = 1"
            ).fetchone()[0])
            if source_total != aggregate:
                raise AuditUnavailable("aggregate_mismatch")
            if source_total + amount > limit:
                raise ValueError("quota_exceeded")
            cursor = db.execute(
                "INSERT INTO reservations(amount, state) VALUES (?, 'held')",
                (amount,),
            )
            db.execute(
                "UPDATE usage SET total = total + ? WHERE singleton = 1",
                (amount,),
            )
            db.commit()
            return int(cursor.lastrowid)
        except Exception:
            db.rollback()
            raise


def transition(path: str | Path, reservation_id: int, *, expected: str, target: str) -> None:
    """Apply a classified ordinary state transition with aggregate coupling."""
    allowed = {("held", "committed"), ("committed", "released")}
    if (expected, target) not in allowed:
        raise ValueError("invalid_transition")
    with closing(_connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                "SELECT amount, state FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if row is None:
                raise KeyError(reservation_id)
            amount, state = int(row[0]), str(row[1])
            if state != expected:
                raise ValueError("state_mismatch")
            db.execute(
                "UPDATE reservations SET state = ? WHERE reservation_id = ?",
                (target, reservation_id),
            )
            if target == "released":
                db.execute(
                    "UPDATE usage SET total = total - ? WHERE singleton = 1",
                    (amount,),
                )
            db.commit()
        except Exception:
            db.rollback()
            raise


def administrative_repair(path: str | Path, *, corrected_total: int) -> None:
    """Represent a privileged repair; force a fresh full audit afterwards."""
    if type(corrected_total) is not int or corrected_total < 0:
        raise ValueError("invalid_total")
    with closing(_connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(
                "UPDATE usage SET total = ? WHERE singleton = 1",
                (corrected_total,),
            )
            db.execute(
                "UPDATE meta SET integrity_epoch = integrity_epoch + 1 "
                "WHERE singleton = 1"
            )
            db.commit()
        except Exception:
            db.rollback()
            raise


def inspect(path: str | Path) -> dict[str, int | None]:
    with closing(_connect(path)) as db:
        epoch, audited_epoch, total = db.execute(
            "SELECT integrity_epoch, audited_epoch, "
            "(SELECT total FROM usage WHERE singleton = 1) FROM meta "
            "WHERE singleton = 1"
        ).fetchone()
        return {
            "integrity_epoch": int(epoch),
            "audited_epoch": int(audited_epoch) if audited_epoch is not None else None,
            "usage": int(total),
            "source_total": _charged_total(db),
        }
