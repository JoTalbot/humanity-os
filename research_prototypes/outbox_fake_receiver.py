"""Durable fake receiver for Outbox crash-window research.

This SQLite-backed receiver is a test fixture, not a provider implementation.
Its transaction atomically records an idempotency key and one synthetic effect.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Self


class ReceiverConflict(RuntimeError):
    """A key was reused with a different canonical request."""


@dataclass(frozen=True)
class ReceiverResult:
    effect_id: str
    replayed: bool


def _canonical_request(request: dict[str, object]) -> str:
    """Encode a strict JSON object with deterministic, unambiguous keys."""
    if not isinstance(request, dict):
        raise TypeError("request_must_be_json_object")

    def validate(value: object) -> None:
        if value is None or isinstance(value, (str, bool, int)):
            return
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("request_numbers_must_be_finite")
            return
        if isinstance(value, list):
            for item in value:
                validate(item)
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    raise TypeError("request_object_keys_must_be_strings")
                validate(item)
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


class SQLiteFakeReceiver:
    """Persist deduplication and the synthetic side effect in one transaction."""

    def __init__(self, database: str | Path) -> None:
        self._connection = sqlite3.connect(
            str(database), timeout=10.0, isolation_level=None
        )
        self._connection.execute("PRAGMA busy_timeout = 10000")
        self._connection.execute("PRAGMA journal_mode = WAL")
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
                SELECT request_digest, effect_id
                FROM receiver_effects
                WHERE scope = ? AND idempotency_key = ?
                """,
                (scope, idempotency_key),
            ).fetchone()
            if existing is not None:
                stored_digest, effect_id = existing
                if stored_digest != digest:
                    raise ReceiverConflict("idempotency_key_payload_mismatch")
                self._connection.commit()
                return ReceiverResult(effect_id, True)

            effect_id = hashlib.sha256(
                f"{scope}\0{idempotency_key}\0{digest}".encode()
            ).hexdigest()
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
        except BaseException:
            if self._connection.in_transaction:
                self._connection.rollback()
            raise

    def effect_count(self) -> int:
        return int(
            self._connection.execute(
                "SELECT COUNT(*) FROM receiver_effects"
            ).fetchone()[0]
        )
