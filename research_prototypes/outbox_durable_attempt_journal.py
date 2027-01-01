"""SQLite-backed research journal for authenticated Outbox attempt evidence.

This prototype tests atomic persistence of immutable attempt records together
with their independently checked count and chain head. It is not production
Outbox storage and does not provide an external anti-rollback anchor.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from collections.abc import Callable
from functools import wraps
from threading import RLock
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Self

from research_prototypes.outbox_bound_evidence_finality import (
    TimedAttempt,
    _digest,
    sign_attempt,
    verify_chain,
)


def _serialized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class AttemptConflict(RuntimeError):
    """An attempt append lost its expected-count compare-and-swap."""


@dataclass(frozen=True)
class AttemptHistory:
    operation_id: str
    idempotency_key: str
    scope_fingerprint: str
    attempt_count: int
    chain_head: str
    records: tuple[TimedAttempt, ...]
    valid: bool
    reason: str


class SQLiteAttemptJournal:
    """Persist each signed attempt and its count/head in one SQLite commit.

    The caller must call append_attempt() and wait for its successful return
    before starting network I/O. A committed row is therefore a conservative
    "send may have started" marker, not proof that bytes reached a receiver.
    """

    def __init__(
        self,
        database: str | Path,
        *,
        signing_key: bytes,
        failpoint: Callable[[str], None] | None = None,
    ) -> None:
        if not isinstance(signing_key, bytes) or not signing_key:
            raise ValueError("signing_key must be non-empty bytes")
        self._signing_key = signing_key
        self._failpoint = failpoint
        self._lock = RLock()
        self._connection = sqlite3.connect(
            str(database), timeout=10.0, isolation_level=None,
            check_same_thread=False,
        )
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 10000")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute("PRAGMA synchronous = FULL")
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS outbox_attempt_operations (
                operation_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL,
                scope_fingerprint TEXT NOT NULL,
                attempt_count INTEGER NOT NULL CHECK (attempt_count >= 0),
                chain_head TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS outbox_attempt_request_bindings (
                operation_id TEXT PRIMARY KEY,
                request_digest TEXT NOT NULL,
                authenticator TEXT NOT NULL,
                FOREIGN KEY (operation_id)
                    REFERENCES outbox_attempt_operations(operation_id)
                    ON DELETE RESTRICT
            );
            CREATE TABLE IF NOT EXISTS outbox_attempt_records (
                operation_id TEXT NOT NULL,
                attempt_index INTEGER NOT NULL CHECK (attempt_index >= 0),
                record_json TEXT NOT NULL,
                record_digest TEXT NOT NULL,
                PRIMARY KEY (operation_id, attempt_index),
                FOREIGN KEY (operation_id)
                    REFERENCES outbox_attempt_operations(operation_id)
                    ON DELETE RESTRICT
            );
            """
        )

    @_serialized
    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def _hit(self, name: str) -> None:
        if self._failpoint is not None:
            self._failpoint(name)

    @_serialized
    def create_operation(
        self, operation_id: str, idempotency_key: str, scope_fingerprint: str
    ) -> None:
        """Create the immutable identity and its empty count/head tuple."""
        for name, value in (
            ("operation_id", operation_id),
            ("idempotency_key", idempotency_key),
            ("scope_fingerprint", scope_fingerprint),
        ):
            if not isinstance(value, str) or not value.isascii() or not value:
                raise ValueError(f"{name} must be a non-empty ASCII string")
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                """
                INSERT INTO outbox_attempt_operations
                    (operation_id, idempotency_key, scope_fingerprint,
                     attempt_count, chain_head)
                VALUES (?, ?, ?, 0, '')
                """,
                (operation_id, idempotency_key, scope_fingerprint),
            )
            self._connection.commit()
        except BaseException:
            if self._connection.in_transaction:
                self._connection.rollback()
            raise

    @_serialized
    def bind_request_digest(self, operation_id: str, request_digest: str) -> None:
        """Persist one HMAC-authenticated request identity before attempt prepare."""
        if (
            not isinstance(request_digest, str)
            or len(request_digest) != 64
            or any(char not in "0123456789abcdef" for char in request_digest)
        ):
            raise ValueError("request_digest_must_be_lowercase_sha256")
        payload = f"outbox-request-v1\\0{operation_id}\\0{request_digest}".encode("ascii")
        authenticator = hmac.new(self._signing_key, payload, hashlib.sha256).hexdigest()
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                """
                INSERT INTO outbox_attempt_request_bindings
                    (operation_id, request_digest, authenticator)
                VALUES (?, ?, ?)
                ON CONFLICT(operation_id) DO NOTHING
                """,
                (operation_id, request_digest, authenticator),
            )
            row = self._connection.execute(
                """
                SELECT request_digest, authenticator
                FROM outbox_attempt_request_bindings WHERE operation_id = ?
                """,
                (operation_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError("request_binding_missing_after_insert")
            stored_digest, stored_authenticator = row
            if (
                not isinstance(stored_digest, str)
                or not isinstance(stored_authenticator, str)
                or not stored_digest.isascii()
                or not stored_authenticator.isascii()
            ):
                raise ValueError("request_binding_record_invalid")
            stored_payload = f"outbox-request-v1\\0{operation_id}\\0{stored_digest}".encode("ascii")
            expected_authenticator = hmac.new(
                self._signing_key, stored_payload, hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(stored_authenticator, expected_authenticator):
                raise ValueError("request_binding_authentication_failed")
            if stored_digest != request_digest:
                raise ValueError("request_payload_mismatch")
            self._connection.commit()
        except BaseException:
            if self._connection.in_transaction:
                self._connection.rollback()
            raise

    @_serialized
    def append_attempt(
        self,
        *,
        operation_id: str,
        capability_revision: str,
        transmitted_at_lower_epoch_seconds: int,
        transmitted_at_upper_epoch_seconds: int,
        max_inflight_commit_delay_seconds: int,
        max_replication_lag_seconds: int,
        clock_uncertainty_seconds: int,
        safety_margin_seconds: int,
        request_digest: str = "",
        expected_attempt_count: int | None = None,
    ) -> TimedAttempt:
        """Commit one signed send-may-have-started record before transport."""
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            operation = self._connection.execute(
                """
                SELECT idempotency_key, scope_fingerprint, attempt_count, chain_head
                FROM outbox_attempt_operations
                WHERE operation_id = ?
                """,
                (operation_id,),
            ).fetchone()
            if operation is None:
                raise KeyError("operation_not_found")
            idempotency_key, scope_fingerprint, count, previous_head = operation
            if expected_attempt_count is not None and count != expected_attempt_count:
                raise AttemptConflict("attempt_count_compare_and_swap_failed")
            record = sign_attempt(
                signing_key=self._signing_key,
                attempt_index=count,
                operation_id=operation_id,
                idempotency_key=idempotency_key,
                scope_fingerprint=scope_fingerprint,
                capability_revision=capability_revision,
                transmitted_at_lower_epoch_seconds=transmitted_at_lower_epoch_seconds,
                transmitted_at_upper_epoch_seconds=transmitted_at_upper_epoch_seconds,
                max_inflight_commit_delay_seconds=max_inflight_commit_delay_seconds,
                max_replication_lag_seconds=max_replication_lag_seconds,
                clock_uncertainty_seconds=clock_uncertainty_seconds,
                safety_margin_seconds=safety_margin_seconds,
                previous_digest=previous_head,
                request_digest=request_digest,
            )
            record_json = json.dumps(
                asdict(record), sort_keys=True, separators=(",", ":")
            )
            record_digest = _digest(record)
            self._connection.execute(
                """
                INSERT INTO outbox_attempt_records
                    (operation_id, attempt_index, record_json, record_digest)
                VALUES (?, ?, ?, ?)
                """,
                (operation_id, count, record_json, record_digest),
            )
            self._hit("after_record_insert")
            updated = self._connection.execute(
                """
                UPDATE outbox_attempt_operations
                SET attempt_count = ?, chain_head = ?
                WHERE operation_id = ? AND attempt_count = ? AND chain_head = ?
                """,
                (count + 1, record_digest, operation_id, count, previous_head),
            )
            if updated.rowcount != 1:
                raise RuntimeError("attempt_head_compare_and_swap_failed")
            self._hit("after_head_update")
            self._connection.commit()
        except BaseException:
            if self._connection.in_transaction:
                self._connection.rollback()
            raise
        self._hit("after_commit")
        return record

    @_serialized
    def load_history(self, operation_id: str) -> AttemptHistory:
        """Read one consistent snapshot and verify every record against count/head."""
        self._connection.execute("BEGIN")
        try:
            operation = self._connection.execute(
                """
                SELECT idempotency_key, scope_fingerprint, attempt_count, chain_head
                FROM outbox_attempt_operations
                WHERE operation_id = ?
                """,
                (operation_id,),
            ).fetchone()
            if operation is None:
                self._connection.commit()
                return AttemptHistory(
                    operation_id, "", "", 0, "", (), False, "operation_not_found"
                )
            idempotency_key, scope_fingerprint, count, chain_head = operation
            rows = self._connection.execute(
                """
                SELECT attempt_index, record_json, record_digest
                FROM outbox_attempt_records
                WHERE operation_id = ?
                ORDER BY attempt_index
                """,
                (operation_id,),
            ).fetchall()
            self._connection.commit()
        except BaseException:
            if self._connection.in_transaction:
                self._connection.rollback()
            raise

        if count == 0 and not rows and chain_head == "":
            return AttemptHistory(
                operation_id, idempotency_key, scope_fingerprint,
                0, "", (), True, "empty_history"
            )
        if len(rows) != count:
            return AttemptHistory(
                operation_id, idempotency_key, scope_fingerprint,
                count, chain_head, (), False, "attempt_count_mismatch"
            )

        records: list[TimedAttempt] = []
        for expected_index, (stored_index, record_json, stored_digest) in enumerate(rows):
            if stored_index != expected_index:
                return AttemptHistory(
                    operation_id, idempotency_key, scope_fingerprint,
                    count, chain_head, (), False, "attempt_sequence_invalid"
                )
            try:
                values = json.loads(record_json)
                if not isinstance(values, dict):
                    raise TypeError("attempt record must be a JSON object")
                record = TimedAttempt(**values)
                # Validate the shape before digesting: _digest() serializes the
                # payload as ASCII and encodes the authenticator, so malformed
                # strings (including NULL and non-ASCII values) must never
                # escape as implementation exceptions.
                string_fields = (
                    "operation_id", "idempotency_key", "scope_fingerprint",
                    "capability_revision", "previous_digest", "authenticator", "request_digest",
                )
                if any(
                    not isinstance(getattr(record, name), str)
                    or not getattr(record, name).isascii()
                    for name in string_fields
                ):
                    raise TypeError("attempt record contains a non-ASCII string field")
                if not record.operation_id or not record.idempotency_key or not record.scope_fingerprint or not record.capability_revision:
                    raise ValueError("attempt record identity fields must be non-empty")
                integer_fields = (
                    "attempt_index", "transmitted_at_lower_epoch_seconds",
                    "transmitted_at_upper_epoch_seconds",
                    "max_inflight_commit_delay_seconds",
                    "max_replication_lag_seconds", "clock_uncertainty_seconds",
                    "safety_margin_seconds",
                )
                if any(
                    not isinstance(getattr(record, name), int)
                    or isinstance(getattr(record, name), bool)
                    or getattr(record, name) < 0
                    for name in integer_fields
                ):
                    raise TypeError("attempt record contains an invalid integer field")
                if record.transmitted_at_upper_epoch_seconds < record.transmitted_at_lower_epoch_seconds:
                    raise ValueError("attempt record has an invalid time interval")
                if not record.authenticator:
                    raise ValueError("attempt authenticator is empty")
                if record.previous_digest and (
                    len(record.previous_digest) != 64
                    or any(c not in "0123456789abcdef" for c in record.previous_digest)
                ):
                    raise ValueError("attempt previous digest is invalid")
                digest = _digest(record)
            except (AttributeError, KeyError, TypeError, ValueError, UnicodeError, OverflowError):
                return AttemptHistory(
                    operation_id, idempotency_key, scope_fingerprint,
                    count, chain_head, (), False, "attempt_record_invalid"
                )
            if digest != stored_digest:
                return AttemptHistory(
                    operation_id, idempotency_key, scope_fingerprint,
                    count, chain_head, (), False, "attempt_digest_mismatch"
                )
            records.append(record)

        verification = verify_chain(
            tuple(records),
            signing_key=self._signing_key,
            expected_operation_id=operation_id,
            expected_idempotency_key=idempotency_key,
            expected_scope_fingerprint=scope_fingerprint,
            expected_attempt_count=count,
            expected_chain_head=chain_head,
        )
        return AttemptHistory(
            operation_id, idempotency_key, scope_fingerprint,
            count, chain_head, tuple(records), verification.valid,
            verification.reason
        )
