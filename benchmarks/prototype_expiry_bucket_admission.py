"""Research-only SQLite expiry-bucket accounting for snapshot admission.

The reservation table remains the source of truth. Transactional global and
per-principal counters are indexed by integer expiry second, bounding admission
aggregation by the enforced 900-second TTL rather than active reservation count.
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

from benchmarks.prototype_sqlite_snapshot_admission import (
    MAX_SQLITE_INTEGER,
    QuotaExceeded,
    QuotaLimits,
    Reservation,
    SQLiteSnapshotAdmission,
)


@dataclass(frozen=True)
class BucketUsage:
    snapshots: int = 0
    rows: int = 0
    id_bytes: int = 0

    def add(self, other: BucketUsage) -> BucketUsage:
        return BucketUsage(
            self.snapshots + other.snapshots,
            self.rows + other.rows,
            self.id_bytes + other.id_bytes,
        )


class SQLiteExpiryBucketAdmission:
    """Independent-connection admission ledger with bounded expiry aggregation.

    This prototype deliberately shares the baseline table names only in its
    own database. Do not open one database with both prototype implementations.
    """

    def __init__(
        self, database: str | Path, limits: QuotaLimits, *, timeout: float = 5.0
    ) -> None:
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
        policy = json.dumps(vars(limits), sort_keys=True, separators=(",", ":"))
        self._policy_fingerprint = hashlib.sha256(policy.encode("utf-8")).hexdigest()
        with closing(self._connect()) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS expiry_bucket_reservations (
                    token TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL,
                    rows INTEGER NOT NULL CHECK (rows >= 0),
                    id_bytes INTEGER NOT NULL CHECK (id_bytes >= 0),
                    expires_at INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_expiry_bucket_reservations_expiry "
                "ON expiry_bucket_reservations(expires_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS expiry_bucket_usage (
                    scope TEXT NOT NULL CHECK (scope IN ('global', 'principal')),
                    principal_id TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    snapshots INTEGER NOT NULL CHECK (snapshots >= 0),
                    rows INTEGER NOT NULL CHECK (rows >= 0),
                    id_bytes INTEGER NOT NULL CHECK (id_bytes >= 0),
                    PRIMARY KEY (scope, principal_id, expires_at)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS expiry_bucket_policy (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    fingerprint TEXT NOT NULL
                )
                """
            )
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT fingerprint FROM expiry_bucket_policy WHERE singleton = 1"
                ).fetchone()
                if row is None:
                    connection.execute(
                        "INSERT INTO expiry_bucket_policy(singleton, fingerprint) VALUES(1, ?)",
                        (self._policy_fingerprint,),
                    )
                elif row["fingerprint"] != self._policy_fingerprint:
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
    def _validate(
        principal_id: str, rows: int, id_bytes: int, now: int, expires_at: int
    ) -> None:
        SQLiteSnapshotAdmission._validate_request(
            principal_id, rows, id_bytes, now, expires_at
        )

    @staticmethod
    def _usage(
        connection: sqlite3.Connection, now: int, principal_id: str | None = None
    ) -> BucketUsage:
        if principal_id is None:
            query = (
                "SELECT snapshots, rows, id_bytes FROM expiry_bucket_usage "
                "WHERE scope = 'global' AND expires_at > ?"
            )
            parameters = (now,)
        else:
            query = (
                "SELECT snapshots, rows, id_bytes FROM expiry_bucket_usage "
                "WHERE scope = 'principal' AND principal_id = ? AND expires_at > ?"
            )
            parameters = (principal_id, now)
        total = BucketUsage()
        for row in connection.execute(query, parameters):
            total = total.add(BucketUsage(row["snapshots"], row["rows"], row["id_bytes"]))
        return total

    @staticmethod
    def _reap(connection: sqlite3.Connection, now: int) -> None:
        connection.execute(
            "DELETE FROM expiry_bucket_reservations WHERE expires_at <= ?", (now,)
        )
        connection.execute("DELETE FROM expiry_bucket_usage WHERE expires_at <= ?", (now,))

    @staticmethod
    def _adjust_bucket(
        connection: sqlite3.Connection,
        *,
        scope: str,
        principal_id: str,
        expires_at: int,
        snapshots: int,
        rows: int,
        id_bytes: int,
    ) -> None:
        connection.execute(
            """
            INSERT INTO expiry_bucket_usage
                (scope, principal_id, expires_at, snapshots, rows, id_bytes)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(scope, principal_id, expires_at) DO UPDATE SET
                snapshots = snapshots + excluded.snapshots,
                rows = rows + excluded.rows,
                id_bytes = id_bytes + excluded.id_bytes
            """,
            (scope, principal_id, expires_at, snapshots, rows, id_bytes),
        )
        connection.execute(
            """
            DELETE FROM expiry_bucket_usage
            WHERE scope = ? AND principal_id = ? AND expires_at = ?
              AND snapshots = 0 AND rows = 0 AND id_bytes = 0
            """,
            (scope, principal_id, expires_at),
        )

    def reserve(
        self,
        principal_id: str,
        *,
        rows: int,
        id_bytes: int,
        now: int,
        expires_at: int,
    ) -> Reservation:
        self._validate(principal_id, rows, id_bytes, now, expires_at)
        token = secrets.token_urlsafe(24)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._reap(connection, now)
                global_usage = self._usage(connection, now)
                principal_usage = self._usage(connection, now, principal_id)
                proposed = {
                    "global_snapshots": global_usage.snapshots + 1,
                    "principal_snapshots": principal_usage.snapshots + 1,
                    "global_rows": global_usage.rows + rows,
                    "principal_rows": principal_usage.rows + rows,
                    "global_id_bytes": global_usage.id_bytes + id_bytes,
                    "principal_id_bytes": principal_usage.id_bytes + id_bytes,
                }
                for name, value in proposed.items():
                    if value > getattr(self._limits, name):
                        raise QuotaExceeded(name)
                connection.execute(
                    """
                    INSERT INTO expiry_bucket_reservations
                        (token, principal_id, rows, id_bytes, expires_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (token, principal_id, rows, id_bytes, expires_at),
                )
                for scope, bucket_principal in (
                    ("global", ""),
                    ("principal", principal_id),
                ):
                    self._adjust_bucket(
                        connection, scope=scope, principal_id=bucket_principal,
                        expires_at=expires_at, snapshots=1, rows=rows, id_bytes=id_bytes,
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
                row = connection.execute(
                    """
                    SELECT principal_id, rows, id_bytes, expires_at
                    FROM expiry_bucket_reservations WHERE token = ?
                    """,
                    (token,),
                ).fetchone()
                if row is None:
                    connection.commit()
                    return False
                deleted = connection.execute(
                    "DELETE FROM expiry_bucket_reservations WHERE token = ?", (token,)
                )
                if deleted.rowcount != 1:
                    raise RuntimeError("reservation_release_race")
                for scope, bucket_principal in (
                    ("global", ""),
                    ("principal", row["principal_id"]),
                ):
                    bucket = connection.execute(
                        """
                        SELECT snapshots, rows, id_bytes FROM expiry_bucket_usage
                        WHERE scope = ? AND principal_id = ? AND expires_at = ?
                        """,
                        (scope, bucket_principal, row["expires_at"]),
                    ).fetchone()
                    if bucket is None or (
                        bucket["snapshots"] < 1
                        or bucket["rows"] < row["rows"]
                        or bucket["id_bytes"] < row["id_bytes"]
                    ):
                        raise RuntimeError("expiry_bucket_invariant_broken")
                    self._adjust_bucket(
                        connection, scope=scope, principal_id=bucket_principal,
                        expires_at=row["expires_at"], snapshots=-1,
                        rows=-row["rows"], id_bytes=-row["id_bytes"],
                    )
                connection.commit()
                return True
            except Exception:
                connection.rollback()
                raise

    def usage(self, *, now: int) -> dict[str, int]:
        if type(now) is not int or not 0 <= now <= MAX_SQLITE_INTEGER:
            raise ValueError("invalid_now")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._reap(connection, now)
                usage = self._usage(connection, now)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return {
            "snapshots": usage.snapshots,
            "rows": usage.rows,
            "id_bytes": usage.id_bytes,
        }

    def reconcile(self, *, now: int) -> dict[str, object]:
        """Compare derived counters with a full reservation-table source scan."""
        if type(now) is not int or now < 0:
            raise ValueError("invalid_now")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN")
            try:
                source_global = BucketUsage()
                source_principals: dict[str, BucketUsage] = {}
                for row in connection.execute(
                    """
                    SELECT principal_id, rows, id_bytes
                    FROM expiry_bucket_reservations WHERE expires_at > ?
                    """,
                    (now,),
                ):
                    item = BucketUsage(1, row["rows"], row["id_bytes"])
                    source_global = source_global.add(item)
                    source_principals[row["principal_id"]] = (
                        source_principals.get(row["principal_id"], BucketUsage()).add(item)
                    )
                bucket_global = self._usage(connection, now)
                bucket_principals: dict[str, BucketUsage] = {}
                for row in connection.execute(
                    """
                    SELECT principal_id, snapshots, rows, id_bytes
                    FROM expiry_bucket_usage
                    WHERE scope = 'principal' AND expires_at > ?
                    """,
                    (now,),
                ):
                    item = BucketUsage(row["snapshots"], row["rows"], row["id_bytes"])
                    bucket_principals[row["principal_id"]] = (
                        bucket_principals.get(row["principal_id"], BucketUsage()).add(item)
                    )
                result = {
                    "global_matches": source_global == bucket_global,
                    "principal_matches": source_principals == bucket_principals,
                    "source_global": vars(source_global),
                    "bucket_global": vars(bucket_global),
                }
                result["consistent"] = (
                    result["global_matches"] and result["principal_matches"]
                )
                connection.commit()
                return result
            except Exception:
                connection.rollback()
                raise
