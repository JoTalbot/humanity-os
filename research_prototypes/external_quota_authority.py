"""Executable research model for crash-safe external quota authority hand-off.

This deliberately uses two independent SQLite files to model separate durability
domains. It is not production code: authentication, network transport, leases,
replication, and authority failover are out of scope.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path


class IdempotencyConflict(ValueError):
    """An idempotency key was reused for a different request."""


class QuotaExceeded(ValueError):
    """The authority cannot reserve the requested capacity."""


class InjectedCrash(RuntimeError):
    """Test-only crash boundary raised by the coordinator."""


def _connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _request_digest(scope: str, amount: int) -> str:
    payload = json.dumps(
        {"scope": scope, "amount": amount},
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()


class SQLiteQuotaAuthority:
    """Authority-owned durable ledger; held/committed/releasing rows consume quota."""

    _CHARGED = ("held", "committed", "release_pending")

    def __init__(self, path: str | Path, limits: dict[str, int]) -> None:
        self.path = str(path)
        self.limits = dict(limits)
        with _connect(self.path) as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS reservations (
                    reservation_id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    request_digest TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    amount INTEGER NOT NULL CHECK(amount > 0),
                    state TEXT NOT NULL CHECK(
                        state IN ('held', 'committed', 'release_pending', 'released')
                    ),
                    sequence INTEGER NOT NULL UNIQUE
                )
                """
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
        db.execute(
            "UPDATE authority_meta SET value = value + 1 WHERE key = 'sequence'"
        )
        return int(
            db.execute(
                "SELECT value FROM authority_meta WHERE key = 'sequence'"
            ).fetchone()["value"]
        )

    @staticmethod
    def _as_dict(row: sqlite3.Row | None) -> dict | None:
        return dict(row) if row is not None else None

    def hold(self, key: str, scope: str, amount: int) -> dict:
        if not key or not scope or isinstance(amount, bool) or not isinstance(amount, int):
            raise ValueError("key, scope and integer amount are required")
        if amount <= 0:
            raise ValueError("amount must be positive")
        if scope not in self.limits:
            raise ValueError("unknown quota scope")
        digest = _request_digest(scope, amount)
        with self._transaction() as db:
            existing = db.execute(
                "SELECT * FROM reservations WHERE idempotency_key = ?", (key,)
            ).fetchone()
            if existing:
                if existing["request_digest"] != digest:
                    raise IdempotencyConflict(key)
                return self._as_dict(existing)

            used = db.execute(
                "SELECT COALESCE(SUM(amount), 0) AS used FROM reservations "
                "WHERE scope = ? AND state IN ('held', 'committed', 'release_pending')",
                (scope,),
            ).fetchone()["used"]
            if used + amount > self.limits[scope]:
                raise QuotaExceeded(scope)

            sequence = self._next_sequence(db)
            reservation_id = hashlib.sha256(
                f"{key}:{digest}".encode()
            ).hexdigest()
            db.execute(
                "INSERT INTO reservations VALUES (?, ?, ?, ?, ?, 'held', ?)",
                (reservation_id, key, digest, scope, amount, sequence),
            )
            return self._as_dict(
                db.execute(
                    "SELECT * FROM reservations WHERE reservation_id = ?",
                    (reservation_id,),
                ).fetchone()
            )

    def transition(self, reservation_id: str, expected: str, target: str) -> dict:
        allowed = {
            ("held", "committed"),
            ("committed", "release_pending"),
            ("release_pending", "released"),
        }
        if (expected, target) not in allowed:
            raise ValueError("invalid state transition")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if row is None:
                raise KeyError(reservation_id)
            if row["state"] == target:
                return self._as_dict(row)
            if row["state"] != expected:
                raise ValueError(f"expected {expected}, found {row['state']}")
            sequence = self._next_sequence(db)
            db.execute(
                "UPDATE reservations SET state = ?, sequence = ? "
                "WHERE reservation_id = ?",
                (target, sequence, reservation_id),
            )
            return self._as_dict(
                db.execute(
                    "SELECT * FROM reservations WHERE reservation_id = ?",
                    (reservation_id,),
                ).fetchone()
            )

    def get(self, reservation_id: str) -> dict | None:
        with _connect(self.path) as db:
            return self._as_dict(
                db.execute(
                    "SELECT * FROM reservations WHERE reservation_id = ?",
                    (reservation_id,),
                ).fetchone()
            )

    def used(self, scope: str) -> int:
        with _connect(self.path) as db:
            return int(
                db.execute(
                    "SELECT COALESCE(SUM(amount), 0) AS used FROM reservations "
                    "WHERE scope = ? AND state IN "
                    "('held', 'committed', 'release_pending')",
                    (scope,),
                ).fetchone()["used"]
            )


class SQLiteQuotaProjection:
    """Rebuildable local projection stored in a different SQLite file."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        with _connect(self.path) as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS reservations (
                    reservation_id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    scope TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    authority_sequence INTEGER NOT NULL
                )
                """
            )

    def apply(self, reservation: dict) -> None:
        with _connect(self.path) as db:
            db.execute(
                """
                INSERT INTO reservations VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(reservation_id) DO UPDATE SET
                    state = excluded.state,
                    authority_sequence = excluded.authority_sequence
                WHERE excluded.authority_sequence > reservations.authority_sequence
                """,
                (
                    reservation["reservation_id"],
                    reservation["idempotency_key"],
                    reservation["scope"],
                    reservation["amount"],
                    reservation["state"],
                    reservation["sequence"],
                ),
            )

    def get(self, reservation_id: str) -> dict | None:
        with _connect(self.path) as db:
            row = db.execute(
                "SELECT * FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            return dict(row) if row else None


class QuotaCoordinator:
    """Coordinates two durable stores; failpoints emulate process death/lost replies."""

    def __init__(
        self,
        authority: SQLiteQuotaAuthority,
        projection: SQLiteQuotaProjection,
        failpoint: Callable[[str], None] | None = None,
    ) -> None:
        self.authority = authority
        self.projection = projection
        self.failpoint = failpoint or (lambda _stage: None)

    def admit(self, key: str, scope: str, amount: int) -> dict:
        held = self.authority.hold(key, scope, amount)
        if held["state"] != "held":
            # Replayed idempotency keys must observe the authority's current
            # lifecycle state rather than trying to recommit a released row.
            self.projection.apply(held)
            return held
        self.failpoint("after_hold")
        self.projection.apply(held)
        self.failpoint("after_projection")
        try:
            committed = self.authority.transition(
                held["reservation_id"], "held", "committed"
            )
        except ValueError:
            # A concurrent release may advance the row after hold() returns.
            current = self.authority.get(held["reservation_id"])
            if current is None or current["state"] not in ("release_pending", "released"):
                raise
            self.projection.apply(current)
            return current
        self.failpoint("after_commit")
        self.projection.apply(committed)
        return committed

    def release(self, reservation_id: str) -> dict:
        current = self.authority.get(reservation_id)
        if current is None:
            raise KeyError(reservation_id)
        if current["state"] == "released":
            # A retry after the authority finalized release must still repair the
            # rebuildable projection before acknowledging the idempotent result.
            self.projection.apply(current)
            return current
        if current["state"] == "committed":
            try:
                pending = self.authority.transition(
                    reservation_id, "committed", "release_pending"
                )
            except ValueError:
                # Another releaser may have advanced the authority after our
                # initial read. Re-read durable state before rejecting a retry.
                current = self.authority.get(reservation_id)
                if current is None:
                    raise KeyError(reservation_id)
                if current["state"] == "released":
                    self.projection.apply(current)
                    return current
                if current["state"] != "release_pending":
                    raise
                pending = current
        elif current["state"] == "release_pending":
            pending = current
        else:
            raise ValueError(f"cannot release reservation in state {current['state']}")
        self.failpoint("after_release_pending")
        self.projection.apply(pending)
        self.failpoint("after_release_projection")
        released = self.authority.transition(
            reservation_id, "release_pending", "released"
        )
        self.failpoint("after_release_finalized")
        self.projection.apply(released)
        return released
