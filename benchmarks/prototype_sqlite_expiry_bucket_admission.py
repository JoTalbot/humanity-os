"""Research prototype for TTL-bucketed SQLite snapshot quota accounting.

The database-wide logical clock is monotonic and integer-second based. With a
maximum reservation TTL of 900 seconds, every live reservation expiry is one
of the next 900 integer seconds, bounding each scope's aggregate scan to at
most 900 buckets rather than O(active reservations). This is not production
persistence or a multi-host recommendation.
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

MAX_TTL_SECONDS = 900
MAX_TOKEN_LENGTH = 128
MAX_SQLITE_INTEGER = (1 << 63) - 1
GLOBAL_SCOPE = "g"


@dataclass(frozen=True)
class BucketLimits:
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
class BucketReservation:
    token: str
    principal_id: str
    rows: int
    id_bytes: int
    expires_at: int


class BucketQuotaExceeded(ValueError):
    """Raised when a reservation would exceed a configured quota."""


class SQLiteExpiryBucketAdmission:
    """Transactional global/principal quota counters grouped by expiry second."""

    def __init__(
        self, database: str | Path, limits: BucketLimits, *, timeout: float = 5.0
    ) -> None:
        if not isinstance(limits, BucketLimits):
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
        payload = json.dumps(vars(limits), sort_keys=True, separators=(",", ":"))
        self._fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        with closing(self._connect()) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS snapshot_bucket_reservations (
                    token TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL,
                    rows INTEGER NOT NULL CHECK (
                        typeof(rows) = 'integer' AND rows >= 0
                    ),
                    id_bytes INTEGER NOT NULL CHECK (
                        typeof(id_bytes) = 'integer' AND id_bytes >= 0
                    ),
                    expires_at INTEGER NOT NULL CHECK (
                        typeof(expires_at) = 'integer' AND expires_at >= 0
                    )
                );
                CREATE INDEX IF NOT EXISTS idx_snapshot_bucket_reservation_expiry
                    ON snapshot_bucket_reservations(expires_at);
                -- Keep corruption detection proportional to invalid rows rather
                -- than scanning the full reservation ledger on every hot-path purge.
                CREATE INDEX IF NOT EXISTS idx_snapshot_bucket_reservation_invalid_expiry
                    ON snapshot_bucket_reservations(expires_at)
                    WHERE typeof(expires_at) != 'integer' OR expires_at < 0;
                -- Expiry cleanup must not erase malformed reservation payloads.
                -- Keep this corruption lookup proportional to invalid rows.
                CREATE INDEX IF NOT EXISTS idx_snapshot_bucket_reservation_invalid_payload
                    ON snapshot_bucket_reservations(token)
                    WHERE typeof(principal_id) != 'text' OR principal_id = ''
                       OR length(principal_id) > 256 OR instr(principal_id, char(0)) > 0
                       OR typeof(rows) != 'integer' OR rows < 0
                       OR typeof(id_bytes) != 'integer' OR id_bytes < 0;
                CREATE TABLE IF NOT EXISTS snapshot_quota_buckets (
                    scope TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    snapshots INTEGER NOT NULL CHECK (
                        typeof(snapshots) = 'integer' AND snapshots >= 0
                    ),
                    rows INTEGER NOT NULL CHECK (
                        typeof(rows) = 'integer' AND rows >= 0
                    ),
                    id_bytes INTEGER NOT NULL CHECK (
                        typeof(id_bytes) = 'integer' AND id_bytes >= 0
                    ),
                    PRIMARY KEY (scope, expires_at)
                );
                CREATE INDEX IF NOT EXISTS idx_snapshot_quota_bucket_expiry
                    ON snapshot_quota_buckets(expires_at);
                CREATE INDEX IF NOT EXISTS idx_snapshot_quota_bucket_invalid_expiry
                    ON snapshot_quota_buckets(expires_at)
                    WHERE typeof(expires_at) != 'integer' OR expires_at < 0;
                -- Independent shadow copy lets bounded reads detect a missing or
                -- scope-relabelled primary bucket without scanning reservations.
                CREATE TABLE IF NOT EXISTS snapshot_quota_bucket_guards (
                    scope TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    snapshots INTEGER NOT NULL CHECK (
                        typeof(snapshots) = 'integer' AND snapshots >= 0
                    ),
                    rows INTEGER NOT NULL CHECK (
                        typeof(rows) = 'integer' AND rows >= 0
                    ),
                    id_bytes INTEGER NOT NULL CHECK (
                        typeof(id_bytes) = 'integer' AND id_bytes >= 0
                    ),
                    PRIMARY KEY (scope, expires_at)
                );
                CREATE INDEX IF NOT EXISTS idx_snapshot_quota_bucket_guard_invalid_expiry
                    ON snapshot_quota_bucket_guards(expires_at)
                    WHERE typeof(expires_at) != 'integer' OR expires_at < 0;
                CREATE TABLE IF NOT EXISTS snapshot_bucket_policy (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    fingerprint TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS snapshot_bucket_clock (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    last_now INTEGER NOT NULL CHECK (
                        typeof(last_now) = 'integer' AND last_now >= 0
                    )
                );
                """
            )
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT fingerprint FROM snapshot_bucket_policy WHERE singleton=1"
                ).fetchone()
                if row is None:
                    connection.execute(
                        "INSERT INTO snapshot_bucket_policy VALUES (1, ?)",
                        (self._fingerprint,),
                    )
                elif row["fingerprint"] != self._fingerprint:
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
        if (
            type(principal_id) is not str or not principal_id
            or len(principal_id) > 256 or "\x00" in principal_id
        ):
            raise ValueError("invalid_principal_id")
        for name, value in (
            ("rows", rows), ("id_bytes", id_bytes), ("now", now),
            ("expires_at", expires_at),
        ):
            if type(value) is not int or not 0 <= value <= MAX_SQLITE_INTEGER:
                raise ValueError(f"invalid_{name}")
        if expires_at <= now or expires_at - now > MAX_TTL_SECONDS:
            raise ValueError("invalid_expiry")

    @staticmethod
    def _advance_clock(connection: sqlite3.Connection, now: int) -> None:
        row = connection.execute(
            "SELECT last_now FROM snapshot_bucket_clock WHERE singleton=1"
        ).fetchone()
        if row is not None:
            last_now = row["last_now"]
            if type(last_now) is not int or last_now < 0:
                raise ValueError("corrupt_bucket_ledger")
            if now < last_now:
                raise ValueError("clock_regression")
        if row is None:
            connection.execute(
                "INSERT INTO snapshot_bucket_clock VALUES (1, ?)", (now,)
            )
        else:
            connection.execute(
                "UPDATE snapshot_bucket_clock SET last_now=? WHERE singleton=1",
                (now,),
            )

    @staticmethod
    def _validate_persisted_expiry(
        connection: sqlite3.Connection, expires_at: int
    ) -> None:
        clock = connection.execute(
            "SELECT last_now FROM snapshot_bucket_clock WHERE singleton=1"
        ).fetchone()
        if clock is None:
            raise ValueError("corrupt_bucket_ledger")
        last_now = clock["last_now"]
        if (
            type(last_now) is not int or last_now < 0
            or expires_at <= last_now
            or expires_at - last_now > MAX_TTL_SECONDS
        ):
            raise ValueError("corrupt_bucket_ledger")

    @staticmethod
    def _scope(principal_id: str) -> str:
        # Prefixing prevents a principal identifier from colliding with global.
        return "p:" + principal_id

    @staticmethod
    def _purge_expired(connection: sqlite3.Connection, now: int) -> None:
        # Invalid expiry keys are never valid in either ledger. Check both
        # tables before the sweep: otherwise a negative or non-integer
        # reservation expiry can be deleted as expired, erasing corruption
        # evidence before the aggregate reader or explicit audit can inspect it.
        for table in (
            "snapshot_bucket_reservations",
            "snapshot_quota_buckets",
            "snapshot_quota_bucket_guards",
        ):
            invalid = connection.execute(
                f"""
                SELECT 1 FROM {table}
                WHERE typeof(expires_at) != 'integer' OR expires_at < 0
                LIMIT 1
                """
            ).fetchone()
            if invalid is not None:
                raise ValueError("corrupt_bucket_ledger")

        malformed_reservation = connection.execute(
            """
            SELECT 1 FROM snapshot_bucket_reservations
            WHERE typeof(principal_id) != 'text' OR principal_id = ''
               OR length(principal_id) > 256 OR instr(principal_id, char(0)) > 0
               OR typeof(rows) != 'integer' OR rows < 0
               OR typeof(id_bytes) != 'integer' OR id_bytes < 0
            LIMIT 1
            """
        ).fetchone()
        if malformed_reservation is not None:
            raise ValueError("corrupt_bucket_ledger")

        # Expiry cleanup already visits the expired reservation range. Before
        # deleting either ledger, compare exact Python-integer aggregates for
        # that range with the due bucket rows. This catches a bucket whose key
        # was moved earlier than its still-live reservation (which would
        # otherwise erase quota usage) without scanning live reservations.
        expected: dict[tuple[str, int], list[int]] = {}
        for reservation in connection.execute(
            """
            SELECT principal_id, rows, id_bytes, expires_at
            FROM snapshot_bucket_reservations
            WHERE expires_at <= ?
            ORDER BY expires_at, principal_id
            """,
            (now,),
        ):
            principal_id = reservation["principal_id"]
            expires_at = reservation["expires_at"]
            rows = reservation["rows"]
            id_bytes = reservation["id_bytes"]
            for scope in (GLOBAL_SCOPE, SQLiteExpiryBucketAdmission._scope(principal_id)):
                totals = expected.setdefault((scope, expires_at), [0, 0, 0])
                totals[0] += 1
                totals[1] += rows
                totals[2] += id_bytes

        actual: dict[tuple[str, int], list[int]] = {}
        for bucket in connection.execute(
            """
            SELECT scope, expires_at, snapshots, rows, id_bytes
            FROM snapshot_quota_buckets
            WHERE expires_at <= ?
            """,
            (now,),
        ):
            scope = bucket["scope"]
            expires_at = bucket["expires_at"]
            values = (bucket["snapshots"], bucket["rows"], bucket["id_bytes"])
            if (
                type(scope) is not str or not scope
                or type(expires_at) is not int or expires_at < 0
                or any(type(value) is not int or value < 0 for value in values)
                or values[0] == 0
            ):
                raise ValueError("corrupt_bucket_ledger")
            key = (scope, expires_at)
            if key in actual:
                raise ValueError("corrupt_bucket_ledger")
            actual[key] = list(values)

        guarded: dict[tuple[str, int], list[int]] = {}
        for bucket in connection.execute(
            """
            SELECT scope, expires_at, snapshots, rows, id_bytes
            FROM snapshot_quota_bucket_guards
            WHERE expires_at <= ?
            """,
            (now,),
        ):
            scope = bucket["scope"]
            expires_at = bucket["expires_at"]
            values = (bucket["snapshots"], bucket["rows"], bucket["id_bytes"])
            if (
                type(scope) is not str or not scope
                or type(expires_at) is not int or expires_at < 0
                or any(type(value) is not int or value < 0 for value in values)
                or values[0] == 0
            ):
                raise ValueError("corrupt_bucket_ledger")
            key = (scope, expires_at)
            if key in guarded:
                raise ValueError("corrupt_bucket_ledger")
            guarded[key] = list(values)

        if actual != expected or guarded != expected:
            raise ValueError("corrupt_bucket_ledger")

        connection.execute(
            "DELETE FROM snapshot_bucket_reservations WHERE expires_at <= ?", (now,)
        )
        connection.execute(
            "DELETE FROM snapshot_quota_buckets WHERE expires_at <= ?", (now,)
        )
        connection.execute(
            "DELETE FROM snapshot_quota_bucket_guards WHERE expires_at <= ?", (now,)
        )

    @staticmethod
    def _totals(
        connection: sqlite3.Connection, scope: str, *, now: int
    ) -> dict[str, int]:
        # The TTL bounds this lookup to at most 900 expiry keys. A separately
        # maintained shadow ledger detects a missing/relabelled primary bucket
        # without scanning the O(active reservations) source-of-truth table.
        latest_valid_expiry = min(now + MAX_TTL_SECONDS, MAX_SQLITE_INTEGER)
        ledgers: list[list[tuple[int, int, int, int]]] = []
        for table in (
            "snapshot_quota_buckets",
            "snapshot_quota_bucket_guards",
        ):
            invalid = connection.execute(
                f"""
                SELECT 1 FROM {table}
                WHERE scope=? AND (expires_at <= ? OR expires_at > ?)
                LIMIT 1
                """,
                (scope, now, latest_valid_expiry),
            ).fetchone()
            if invalid is not None:
                raise ValueError("corrupt_bucket_ledger")
            rows = []
            for row in connection.execute(
                f"""
                SELECT expires_at, snapshots, rows, id_bytes
                FROM {table}
                WHERE scope=? AND expires_at > ? AND expires_at <= ?
                ORDER BY expires_at
                """,
                (scope, now, latest_valid_expiry),
            ):
                values = (
                    row["expires_at"], row["snapshots"], row["rows"], row["id_bytes"]
                )
                if (
                    type(values[0]) is not int or values[0] < 0
                    or any(type(value) is not int or value < 0 for value in values[1:])
                    or values[1] == 0
                ):
                    raise ValueError("corrupt_bucket_ledger")
                rows.append(values)
            ledgers.append(rows)

        if ledgers[0] != ledgers[1]:
            raise ValueError("corrupt_bucket_ledger")

        totals = {"snapshots": 0, "rows": 0, "id_bytes": 0}
        for _, snapshots, rows, id_bytes in ledgers[0]:
            totals["snapshots"] += snapshots
            totals["rows"] += rows
            totals["id_bytes"] += id_bytes
        return totals

    @staticmethod
    def _add_bucket(
        connection: sqlite3.Connection,
        scope: str,
        expires_at: int,
        rows: int,
        id_bytes: int,
    ) -> None:
        for table in (
            "snapshot_quota_buckets",
            "snapshot_quota_bucket_guards",
        ):
            connection.execute(
                f"""
                INSERT INTO {table}
                    (scope, expires_at, snapshots, rows, id_bytes)
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT(scope, expires_at) DO UPDATE SET
                    snapshots=snapshots + 1,
                    rows=rows + excluded.rows,
                    id_bytes=id_bytes + excluded.id_bytes
                """,
                (scope, expires_at, rows, id_bytes),
            )

    def reserve(
        self, principal_id: str, *, rows: int, id_bytes: int, now: int,
        expires_at: int,
    ) -> BucketReservation:
        self._validate(principal_id, rows, id_bytes, now, expires_at)
        token = secrets.token_urlsafe(24)
        principal_scope = self._scope(principal_id)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._advance_clock(connection, now)
                self._purge_expired(connection, now)
                global_usage = self._totals(connection, GLOBAL_SCOPE, now=now)
                principal_usage = self._totals(connection, principal_scope, now=now)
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
                        raise BucketQuotaExceeded(name)
                connection.execute(
                    """
                    INSERT INTO snapshot_bucket_reservations
                        (token, principal_id, rows, id_bytes, expires_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (token, principal_id, rows, id_bytes, expires_at),
                )
                self._add_bucket(connection, GLOBAL_SCOPE, expires_at, rows, id_bytes)
                self._add_bucket(
                    connection, principal_scope, expires_at, rows, id_bytes
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return BucketReservation(token, principal_id, rows, id_bytes, expires_at)

    def release(self, token: str) -> bool:
        if type(token) is not str or not token or len(token) > MAX_TOKEN_LENGTH:
            raise ValueError("invalid_token")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                reservation = connection.execute(
                    """
                    SELECT principal_id, rows, id_bytes, expires_at
                    FROM snapshot_bucket_reservations WHERE token=?
                    """,
                    (token,),
                ).fetchone()
                if reservation is None:
                    connection.commit()
                    return False
                principal_id = reservation["principal_id"]
                rows = reservation["rows"]
                id_bytes = reservation["id_bytes"]
                expires_at = reservation["expires_at"]
                if (
                    type(principal_id) is not str or not principal_id
                    or len(principal_id) > 256 or "\x00" in principal_id
                    or type(rows) is not int or rows < 0
                    or type(id_bytes) is not int or id_bytes < 0
                    or type(expires_at) is not int or expires_at < 0
                ):
                    raise ValueError("corrupt_bucket_ledger")
                self._validate_persisted_expiry(connection, expires_at)
                scopes = (GLOBAL_SCOPE, self._scope(principal_id))
                # Validate both aggregate rows before mutating either one.
                # CHECK-bypassed negative/text counters or an aggregate smaller
                # than this reservation must not be arithmetically decremented.
                for table in (
                    "snapshot_quota_buckets",
                    "snapshot_quota_bucket_guards",
                ):
                    for scope in scopes:
                        bucket = connection.execute(
                            f"""
                            SELECT snapshots, rows, id_bytes
                            FROM {table}
                            WHERE scope=? AND expires_at=?
                            """,
                            (scope, expires_at),
                        ).fetchone()
                        if bucket is None:
                            raise ValueError("corrupt_bucket_ledger")
                        snapshots = bucket["snapshots"]
                        bucket_rows = bucket["rows"]
                        bucket_id_bytes = bucket["id_bytes"]
                        if (
                            type(snapshots) is not int or snapshots < 1
                            or type(bucket_rows) is not int or bucket_rows < rows
                            or type(bucket_id_bytes) is not int
                            or bucket_id_bytes < id_bytes
                            or (
                                snapshots == 1
                                and (bucket_rows != rows or bucket_id_bytes != id_bytes)
                            )
                        ):
                            raise ValueError("corrupt_bucket_ledger")
                connection.execute(
                    "DELETE FROM snapshot_bucket_reservations WHERE token=?", (token,)
                )
                for table in (
                    "snapshot_quota_buckets",
                    "snapshot_quota_bucket_guards",
                ):
                    for scope in scopes:
                        updated = connection.execute(
                            f"""
                            UPDATE {table} SET
                                snapshots=snapshots - 1,
                                rows=rows - ?,
                                id_bytes=id_bytes - ?
                            WHERE scope=? AND expires_at=?
                            """,
                            (rows, id_bytes, scope, expires_at),
                        )
                        if updated.rowcount != 1:
                            raise ValueError("corrupt_bucket_ledger")
                        connection.execute(
                            f"""
                            DELETE FROM {table}
                            WHERE scope=? AND expires_at=? AND snapshots=0
                              AND rows=0 AND id_bytes=0
                            """,
                            (scope, expires_at),
                        )
                connection.commit()
                return True
            except Exception:
                connection.rollback()
                raise


    def audit_consistency(self) -> dict[str, int]:
        """Compare every persisted quota bucket with reservation-derived totals.

        This is an explicit, read-only integrity audit, not part of the bounded
        admission hot path. It detects plausible under/over-count drift without
        silently repairing the ledger.
        """
        with closing(self._connect()) as connection:
            connection.execute("BEGIN")
            try:
                expected: dict[tuple[str, int], list[int]] = {}
                reservation_count = 0
                for reservation in connection.execute(
                    """
                    SELECT principal_id, rows, id_bytes, expires_at
                    FROM snapshot_bucket_reservations
                    """
                ):
                    principal_id = reservation["principal_id"]
                    rows = reservation["rows"]
                    id_bytes = reservation["id_bytes"]
                    expires_at = reservation["expires_at"]
                    if (
                        type(principal_id) is not str or not principal_id
                        or len(principal_id) > 256 or "\x00" in principal_id
                        or type(rows) is not int or rows < 0
                        or type(id_bytes) is not int or id_bytes < 0
                        or type(expires_at) is not int or expires_at < 0
                    ):
                        raise ValueError("corrupt_bucket_ledger")
                    self._validate_persisted_expiry(connection, expires_at)
                    reservation_count += 1
                    for scope in (GLOBAL_SCOPE, self._scope(principal_id)):
                        totals = expected.setdefault((scope, expires_at), [0, 0, 0])
                        totals[0] += 1
                        totals[1] += rows
                        totals[2] += id_bytes

                actual: dict[tuple[str, int], list[int]] = {}
                for bucket in connection.execute(
                    """
                    SELECT scope, expires_at, snapshots, rows, id_bytes
                    FROM snapshot_quota_buckets
                    """
                ):
                    scope = bucket["scope"]
                    expires_at = bucket["expires_at"]
                    values = (bucket["snapshots"], bucket["rows"], bucket["id_bytes"])
                    if (
                        type(scope) is not str or not scope
                        or type(expires_at) is not int or expires_at < 0
                        or any(type(value) is not int or value < 0 for value in values)
                        or values[0] == 0
                    ):
                        raise ValueError("corrupt_bucket_ledger")
                    key = (scope, expires_at)
                    if key in actual:
                        raise ValueError("corrupt_bucket_ledger")
                    actual[key] = list(values)

                guarded: dict[tuple[str, int], list[int]] = {}
                for bucket in connection.execute(
                    """
                    SELECT scope, expires_at, snapshots, rows, id_bytes
                    FROM snapshot_quota_bucket_guards
                    """
                ):
                    scope = bucket["scope"]
                    expires_at = bucket["expires_at"]
                    values = (bucket["snapshots"], bucket["rows"], bucket["id_bytes"])
                    if (
                        type(scope) is not str or not scope
                        or type(expires_at) is not int or expires_at < 0
                        or any(type(value) is not int or value < 0 for value in values)
                        or values[0] == 0
                    ):
                        raise ValueError("corrupt_bucket_ledger")
                    key = (scope, expires_at)
                    if key in guarded:
                        raise ValueError("corrupt_bucket_ledger")
                    guarded[key] = list(values)

                if actual != expected or guarded != expected:
                    raise ValueError("corrupt_bucket_ledger")
                connection.commit()
                return {
                    "reservations": reservation_count,
                    "buckets": len(actual),
                }
            except Exception:
                connection.rollback()
                raise

    def usage(self, *, now: int) -> dict[str, int]:
        if type(now) is not int or not 0 <= now <= MAX_SQLITE_INTEGER:
            raise ValueError("invalid_now")
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._advance_clock(connection, now)
                self._purge_expired(connection, now)
                totals = self._totals(connection, GLOBAL_SCOPE, now=now)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return totals
