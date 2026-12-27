"""Research model for crash-safe, sequence-contiguous quota projection replay.

The authority retains an append-only event stream in the same SQLite
transaction as each reservation transition. A separate projection applies
bounded pages and advances its checkpoint atomically with projected rows.
This is a single-host SQLite model, not a distributed replication protocol.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_STATES = {"held", "committed", "release_pending", "released"}


def _connect(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    return db


class SQLiteEventAuthority:
    """Durable reservation state plus a retained, ordered event history."""

    def __init__(self, path: str | Path, limits: dict[str, int]) -> None:
        self.path = str(path)
        self.limits = dict(limits)
        with _connect(self.path) as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS reservations (
                    reservation_id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    scope TEXT NOT NULL,
                    amount INTEGER NOT NULL CHECK(amount > 0),
                    state TEXT NOT NULL,
                    sequence INTEGER NOT NULL UNIQUE
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS authority_events (
                    sequence INTEGER PRIMARY KEY,
                    reservation_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    state TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS authority_meta "
                "(key TEXT PRIMARY KEY, value INTEGER NOT NULL)"
            )
            db.execute(
                "INSERT OR IGNORE INTO authority_meta(key, value) VALUES ('sequence', 0)"
            )

    @contextmanager
    def _transaction(self):
        db = _connect(self.path)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _next_sequence(db: sqlite3.Connection) -> int:
        db.execute("UPDATE authority_meta SET value=value+1 WHERE key='sequence'")
        row = db.execute(
            "SELECT value FROM authority_meta WHERE key='sequence'"
        ).fetchone()
        return int(row["value"])

    @staticmethod
    def _record_event(db: sqlite3.Connection, row: sqlite3.Row) -> None:
        db.execute(
            "INSERT INTO authority_events VALUES (?, ?, ?, ?, ?, ?)",
            (
                row["sequence"],
                row["reservation_id"],
                row["idempotency_key"],
                row["scope"],
                row["amount"],
                row["state"],
            ),
        )

    def hold(self, key: str, scope: str, amount: int) -> dict[str, Any]:
        if not isinstance(key, str) or not key or not isinstance(scope, str) or not scope:
            raise ValueError("key and scope are required")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ValueError("amount must be a positive integer")
        if scope not in self.limits:
            raise ValueError("unknown quota scope")
        with self._transaction() as db:
            existing = db.execute(
                "SELECT * FROM reservations WHERE idempotency_key=?", (key,)
            ).fetchone()
            if existing is not None:
                if existing["scope"] != scope or existing["amount"] != amount:
                    raise ValueError("idempotency conflict")
                return dict(existing)
            used = db.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM reservations "
                "WHERE scope=? AND state IN ('held','committed','release_pending')",
                (scope,),
            ).fetchone()["total"]
            if used + amount > self.limits[scope]:
                raise ValueError("quota exceeded")
            sequence = self._next_sequence(db)
            reservation_id = f"reservation-{sequence}"
            db.execute(
                "INSERT INTO reservations VALUES (?, ?, ?, ?, 'held', ?)",
                (reservation_id, key, scope, amount, sequence),
            )
            row = db.execute(
                "SELECT * FROM reservations WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
            self._record_event(db, row)
            return dict(row)

    def transition(self, reservation_id: str, target: str) -> dict[str, Any]:
        allowed = {
            "held": {"committed"},
            "committed": {"release_pending"},
            "release_pending": {"released"},
        }
        if target not in _STATES:
            raise ValueError("unknown target state")
        with self._transaction() as db:
            current = db.execute(
                "SELECT * FROM reservations WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
            if current is None:
                raise KeyError(reservation_id)
            if current["state"] == target:
                return dict(current)
            if target not in allowed.get(current["state"], set()):
                raise ValueError("invalid state transition")
            sequence = self._next_sequence(db)
            db.execute(
                "UPDATE reservations SET state=?, sequence=? WHERE reservation_id=?",
                (target, sequence, reservation_id),
            )
            updated = db.execute(
                "SELECT * FROM reservations WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
            self._record_event(db, updated)
            return dict(updated)

    def events_after(self, sequence: int, limit: int = 100) -> list[dict[str, Any]]:
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
            raise ValueError("sequence must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be in [1, 1000]")
        with _connect(self.path) as db:
            rows = db.execute(
                "SELECT * FROM authority_events WHERE sequence>? "
                "ORDER BY sequence LIMIT ?",
                (sequence, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def used(self, scope: str) -> int:
        with _connect(self.path) as db:
            row = db.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM reservations "
                "WHERE scope=? AND state IN ('held','committed','release_pending')",
                (scope,),
            ).fetchone()
            return int(row["total"])


class SQLiteEventProjection:
    """Rebuildable projection with an atomic last-applied event checkpoint."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        with _connect(self.path) as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS reservations (
                    reservation_id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    scope TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    authority_sequence INTEGER NOT NULL
                )"""
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS projection_meta "
                "(key TEXT PRIMARY KEY, value INTEGER NOT NULL)"
            )
            db.execute(
                "INSERT OR IGNORE INTO projection_meta(key, value) "
                "VALUES ('last_sequence', 0)"
            )

    @contextmanager
    def _transaction(self):
        db = _connect(self.path)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def checkpoint(self) -> int:
        with _connect(self.path) as db:
            row = db.execute(
                "SELECT value FROM projection_meta WHERE key='last_sequence'"
            ).fetchone()
            return int(row["value"])

    def apply_page(self, events: list[dict[str, Any]]) -> int:
        """Apply a contiguous page; reject gaps and roll back the entire page."""
        if not isinstance(events, list):
            raise TypeError("events must be a list")
        with self._transaction() as db:
            checkpoint = int(
                db.execute(
                    "SELECT value FROM projection_meta WHERE key='last_sequence'"
                ).fetchone()["value"]
            )
            applied_checkpoint = checkpoint
            expected = checkpoint + 1
            saw_new_event = False
            for event in events:
                if not isinstance(event, dict):
                    raise TypeError("invalid event")
                sequence = event.get("sequence")
                if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                    raise ValueError("invalid event sequence")
                if event.get("state") not in _STATES:
                    raise ValueError("invalid event state")
                required = ("reservation_id", "idempotency_key", "scope")
                if any(not isinstance(event.get(key), str) or not event[key] for key in required):
                    raise ValueError("invalid event identity")
                amount = event.get("amount")
                if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
                    raise ValueError("invalid event amount")
                if sequence <= applied_checkpoint:
                    if saw_new_event:
                        raise ValueError("authority event page is not ordered")
                    continue  # structurally valid replay of the pre-page prefix
                if sequence != expected:
                    raise ValueError("authority event sequence gap")
                saw_new_event = True
                existing = db.execute(
                    "SELECT idempotency_key, scope, amount, state FROM reservations "
                    "WHERE reservation_id=?",
                    (event["reservation_id"],),
                ).fetchone()
                if existing is None:
                    if event["state"] != "held":
                        raise ValueError("invalid initial authority event state")
                else:
                    if (
                        existing["idempotency_key"] != event["idempotency_key"]
                        or existing["scope"] != event["scope"]
                        or existing["amount"] != amount
                    ):
                        raise ValueError("authority event identity changed")
                    allowed = {
                        "held": {"committed"},
                        "committed": {"release_pending"},
                        "release_pending": {"released"},
                    }
                    if event["state"] not in allowed.get(existing["state"], set()):
                        raise ValueError("invalid authority event transition")
                db.execute(
                    """INSERT INTO reservations VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(reservation_id) DO UPDATE SET
                        state=excluded.state,
                        authority_sequence=excluded.authority_sequence
                    WHERE excluded.authority_sequence > reservations.authority_sequence""",
                    (
                        event["reservation_id"],
                        event["idempotency_key"],
                        event["scope"],
                        amount,
                        event["state"],
                        sequence,
                    ),
                )
                checkpoint = sequence
                expected += 1
            db.execute(
                "UPDATE projection_meta SET value=? WHERE key='last_sequence'",
                (checkpoint,),
            )
            return checkpoint

    def get(self, reservation_id: str) -> dict[str, Any] | None:
        with _connect(self.path) as db:
            row = db.execute(
                "SELECT * FROM reservations WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def reconcile(self, authority: SQLiteEventAuthority, page_size: int = 100) -> int:
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 1000:
            raise ValueError("page_size must be in [1, 1000]")
        while True:
            page = authority.events_after(self.checkpoint(), page_size)
            if not page:
                return self.checkpoint()
            before = self.checkpoint()
            after = self.apply_page(page)
            if after == before:
                raise RuntimeError("replay made no checkpoint progress")
