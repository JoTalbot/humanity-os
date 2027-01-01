"""Durable fake receiver for Outbox crash-window research.

This SQLite-backed receiver is a test fixture, not a provider implementation.
Its transaction atomically records an idempotency key and one synthetic effect.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Self


class ReceiverConflict(RuntimeError):
    """A key was reused with a different canonical request."""


class ReceiverIntegrityError(RuntimeError):
    """A persisted receiver result failed its integrity checks."""


@dataclass(frozen=True)
class ReceiverResult:
    effect_id: str
    replayed: bool


def _canonical_request(request: dict[str, object]) -> str:
    """Encode a strict JSON object with deterministic, unambiguous keys."""
    if not isinstance(request, dict):
        raise TypeError("request_must_be_json_object")

    active_containers: set[int] = set()

    def validate(value: object) -> None:
        if value is None or isinstance(value, (str, bool, int)):
            return
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("request_numbers_must_be_finite")
            return
        if isinstance(value, (list, dict)):
            identity = id(value)
            if identity in active_containers:
                raise TypeError("request_must_not_contain_circular_references")
            active_containers.add(identity)
            try:
                if isinstance(value, list):
                    for item in value:
                        validate(item)
                else:
                    for key, item in value.items():
                        if not isinstance(key, str):
                            raise TypeError("request_object_keys_must_be_strings")
                        validate(item)
            finally:
                active_containers.remove(identity)
            return
        raise TypeError("request_contains_non_json_value")

    validate(request)
    return json.dumps(
        request,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def canonical_request_digest(request: dict[str, object]) -> str:
    """Return the stable SHA-256 digest used by receiver idempotency."""
    canonical = _canonical_request(request)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


class SQLiteFakeReceiver:
    """Persist deduplication and the synthetic side effect in one transaction."""

    def __init__(self, database: str | Path) -> None:
        # Each coordinator owns a receiver instance; dispatch may run on a worker
        # thread after construction, so permit connection handoff across threads.
        # Concurrent calls on one instance remain serialized by its caller.
        self._connection = sqlite3.connect(
            str(database), timeout=10.0, isolation_level=None,
            check_same_thread=False,
        )
        self._connection.execute("PRAGMA busy_timeout = 10000")
        # journal_mode changes database-wide state and can return SQLITE_BUSY
        # immediately even with busy_timeout configured. Concurrent first
        # opens must re-check the mode and retry only this initialization race.
        wal_deadline = time.monotonic() + 10.0
        while True:
            mode = self._connection.execute("PRAGMA journal_mode").fetchone()[0]
            if mode.lower() == "wal":
                break
            try:
                self._connection.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or time.monotonic() >= wal_deadline:
                    self._connection.close()
                    raise
                time.sleep(0.01)
        self._connection.execute("PRAGMA synchronous = FULL")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS receiver_effects (
                scope TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                request_digest TEXT NOT NULL,
                effect_id TEXT NOT NULL,
                result_json TEXT NOT NULL,
                PRIMARY KEY (scope, idempotency_key)
            )
            """
        )

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def apply(
        self, *, scope: str, idempotency_key: str, request: dict[str, object]
    ) -> ReceiverResult:
        """Apply once, or return the original result for an identical retry."""
        for name, value in (
            ("scope", scope),
            ("idempotency_key", idempotency_key),
        ):
            if (
                not isinstance(value, str)
                or not value
                or not value.strip()
                or not value.isascii()
                or "\0" in value
            ):
                raise ValueError(f"{name}_must_be_non_empty_ascii")
        canonical = _canonical_request(request)
        digest = hashlib.sha256(canonical.encode("ascii")).hexdigest()
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            existing = self._connection.execute(
                """
                SELECT request_digest, effect_id, result_json
                FROM receiver_effects
                WHERE scope = ? AND idempotency_key = ?
                """,
                (scope, idempotency_key),
            ).fetchone()
            if existing is not None:
                stored_digest, effect_id, result_json = existing
                if stored_digest != digest:
                    raise ReceiverConflict("idempotency_key_payload_mismatch")
                if (
                    not isinstance(result_json, str)
                    or result_json != canonical
                    or hashlib.sha256(result_json.encode("ascii")).hexdigest()
                    != stored_digest
                    or effect_id
                    != self._effect_id(scope, idempotency_key, stored_digest)
                ):
                    raise ReceiverIntegrityError("persisted_receiver_result_corrupt")
                self._connection.commit()
                return ReceiverResult(effect_id, True)

            effect_id = self._effect_id(scope, idempotency_key, digest)
            self._connection.execute(
                """
                INSERT INTO receiver_effects
                    (scope, idempotency_key, request_digest, effect_id, result_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (scope, idempotency_key, digest, effect_id, canonical),
            )
            self._connection.commit()
            return ReceiverResult(effect_id, False)
        except (sqlite3.Error, ReceiverConflict, ReceiverIntegrityError):
            if self._connection.in_transaction:
                self._connection.rollback()
            raise

    def inspect_effect(
        self, *, scope: str, idempotency_key: str
    ) -> tuple[str, str] | None:
        """Return persisted digest and canonical payload for research assertions."""
        row = self._connection.execute(
            """
            SELECT request_digest, result_json FROM receiver_effects
            WHERE scope = ? AND idempotency_key = ?
            """,
            (scope, idempotency_key),
        ).fetchone()
        if row is None:
            return None
        digest, result_json = row
        return str(digest), str(result_json)

    @staticmethod
    def _effect_id(scope: str, idempotency_key: str, digest: str) -> str:
        # JSON array encoding is injective for this validated string tuple;
        # unlike a delimiter join, embedded backslash sequences cannot alias.
        identity_bytes = json.dumps(
            [scope, idempotency_key, digest],
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("ascii")
        return hashlib.sha256(identity_bytes).hexdigest()

    def effect_count(self) -> int:
        return int(
            self._connection.execute(
                "SELECT COUNT(*) FROM receiver_effects"
            ).fetchone()[0]
        )
