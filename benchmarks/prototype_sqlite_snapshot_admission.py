"""Research-only SQLite-backed aggregate admission ledger for snapshot manifests.

Each operation opens its own connection and uses BEGIN IMMEDIATE so independent
threads/processes serialize quota checks and reservations in the same database.
This is a prototype, not production persistence or a deployment recommendation.
"""
from __future__ import annotations

import hashlib
import json
import math
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

MAX_RESERVATION_TTL_SECONDS = 900
MAX_SQLITE_INTEGER = (1 << 63) - 1


@dataclass(frozen=True)
class QuotaLimits:
    global_snapshots: int
    principal_snapshots: int
    global_rows: int
    principal_rows: int
    global_id_bytes: int
    principal_id_bytes: int

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if type(value) is not int or not 1 <= value <= MAX_SQLITE_INTEGER:
                raise ValueError(f"invalid_{name}")


@dataclass(frozen=True)
class Reservation:
    token: str
    principal_id: str
    rows: int
    id_bytes: int
    expires_at: int


class QuotaExceeded(ValueError):
    """Raised when a reservation would exceed an aggregate quota."""


class SQLiteSnapshotAdmission:
    """Transactional quota ledger shared by clients using the same SQLite file."""

    def __init__(self, database: str | Path, limits: QuotaLimits, *, timeout: float = 5.0):
        if not isinstance(limits, QuotaLimits):
            raise TypeError("invalid_limits")
        if type(timeout) not in (int, float):
            raise ValueError("invalid_timeout")
        try:
            normalized_timeout = float(timeout)
        except (OverflowError, ValueError):
            raise ValueError("invalid_timeout") from None
        if not math.isfinite(normalized_timeout) or normalized_timeout <= 0:
            raise ValueError("invalid_timeout")
        self._database = str(database)
        if not self._database or self._database == ":memory:":
            raise ValueError("database_must_be_file_backed")
        self._limits = limits
        self._timeout = normalized_timeout
        policy_payload = json.dumps(vars(limits), sort_keys=True, separators=(",", ":"))
        self._policy_fingerprint = hashlib.sha256(policy_payload.encode("utf-8")).hexdigest()
        with closing(self._connect()) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS snapshot_admission_reservations (
                    token TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL,
                    rows INTEGER NOT NULL CHECK (rows >= 0),
                    id_bytes INTEGER NOT NULL CHECK (id_bytes >= 0),
                    expires_at INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_snapshot_admission_expiry "
                "ON snapshot_admission_reservations(expires_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_snapshot_admission_principal_expiry "
                "ON snapshot_admission_reservations(principal_id, expires_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS snapshot_admission_policy (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    fingerprint TEXT NOT NULL
                )
                """
            )
            connection.execute("BEGIN IMMEDIATE")
            try:
                stored_policy = connection.execute(
                    "SELECT fingerprint FROM snapshot_admission_policy WHERE singleton = 1"
                ).fetchone()
                if stored_policy is None:
                    connection.execute(
                        "INSERT INTO snapshot_admission_policy (singleton, fingerprint) "
                        "VALUES (1, ?)",
                        (self._policy_fingerprint,),
                    )
                elif stored_policy["fingerprint"] != self._policy_fingerprint:
                    raise ValueError("quota_policy_mismatch")
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._database, timeout=self._timeout)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _validate_request(
        principal_id: str, rows: int, id_bytes: int, now: int, expires_at: int
    ) -> None:
        if type(principal_id) is not str or not principal_id or len(principal_id) > 256:
            raise ValueError("invalid_principal_id")
        for name, value in (
            ("rows", rows), ("id_bytes", id_bytes), ("now", now), ("expires_at", expires_at)
        ):
            if type(value) is not int or not 0 <= value <= MAX_SQLITE_INTEGER:
                raise ValueError(f"invalid_{name}")
        if expires_at <= now or expires_at - now > MAX_RESERVATION_TTL_SECONDS:
            raise ValueError("invalid_expiry")

    def reserve(
        self,
        principal_id: str,
        *,
        rows: int,
        id_bytes: int,
        now: int,
        expires_at: int,
    ) -> Reservation:
        self._validate_request(principal_id, rows, id_bytes, now, expires_at)
        token = secrets.token_urlsafe(24)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    "DELETE FROM snapshot_admission_reservations WHERE expires_at <= ?",
                    (now,),
                )
                try:
                    global_usage = connection.execute(
                        """
                        SELECT COUNT(*) AS snapshots, COALESCE(SUM(rows), 0) AS rows,
                               COALESCE(SUM(id_bytes), 0) AS id_bytes
                        FROM snapshot_admission_reservations WHERE expires_at > ?
                        """,
                        (now,),
                    ).fetchone()
                    principal_usage = connection.execute(
                        """
                        SELECT COUNT(*) AS snapshots, COALESCE(SUM(rows), 0) AS rows,
                               COALESCE(SUM(id_bytes), 0) AS id_bytes
                        FROM snapshot_admission_reservations
                        WHERE principal_id = ? AND expires_at > ?
                        """,
                        (principal_id, now),
                    ).fetchone()
                except sqlite3.OperationalError as exc:
                    if "integer overflow" not in str(exc).lower():
                        raise
                    # Every configured aggregate ceiling fits in signed SQLite
                    # INTEGER. An unrepresentable SUM therefore exceeds policy.
                    raise QuotaExceeded("aggregate_usage_overflow") from None
                proposed = {
                    "global_snapshots": global_usage["snapshots"] + 1,
                    "principal_snapshots": principal_usage["snapshots"] + 1,
                    "global_rows": global_usage["rows"] + rows,
                    "principal_rows": principal_usage["rows"] + rows,
                    "global_id_bytes": global_usage["id_bytes"] + id_bytes,
                    "principal_id_bytes": principal_usage["id_bytes"] + id_bytes,
                }
                for name, value in proposed.items():
                    if value > getattr(self._limits, name):
                        raise QuotaExceeded(name)
                connection.execute(
                    """
                    INSERT INTO snapshot_admission_reservations
                        (token, principal_id, rows, id_bytes, expires_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (token, principal_id, rows, id_bytes, expires_at),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return Reservation(token, principal_id, rows, id_bytes, expires_at)

    def release(self, token: str) -> bool:
        if type(token) is not str or not token:
            raise ValueError("invalid_token")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                cursor = connection.execute(
                    "DELETE FROM snapshot_admission_reservations WHERE token = ?", (token,)
                )
                connection.commit()
                return cursor.rowcount == 1
            except Exception:
                connection.rollback()
                raise

    def usage(self, *, now: int) -> dict[str, int]:
        if type(now) is not int or not 0 <= now <= MAX_SQLITE_INTEGER:
            raise ValueError("invalid_now")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    "DELETE FROM snapshot_admission_reservations WHERE expires_at <= ?",
                    (now,),
                )
                row = connection.execute(
                    """
                    SELECT COUNT(*) AS snapshots, COALESCE(SUM(rows), 0) AS rows,
                           COALESCE(SUM(id_bytes), 0) AS id_bytes
                    FROM snapshot_admission_reservations WHERE expires_at > ?
                    """,
                    (now,),
                ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return {key: int(row[key]) for key in ("snapshots", "rows", "id_bytes")}
