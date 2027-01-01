"""SQLite authority-promotion witness model for Outbox recovery research.

Research fixture only: it models a durable local CAS ledger, not an independent
anti-rollback authority or a production authorization service.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Self


class AuthorityPromotionConflict(RuntimeError):
    """A stale or invalid authority promotion was rejected."""


class AuthorityPromotionEquivocation(AuthorityPromotionConflict):
    """A promotion request ID was reused with different contents."""


class AuthorityPromotionIntegrityError(AuthorityPromotionConflict):
    """The retained promotion ledger is malformed or inconsistent."""


@dataclass(frozen=True)
class AuthorityVersion:
    incarnation_id: str
    epoch: int


@dataclass(frozen=True)
class PromotionReceipt:
    request_id: str
    previous: AuthorityVersion
    current: AuthorityVersion
    request_digest: str
    replayed: bool


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


class SQLiteAuthorityPromotionWitness:
    """Atomic local promotion CAS plus durable idempotency-result ledger."""

    def __init__(self, path: str | Path, *, genesis_incarnation: str, genesis_epoch: int = 0):
        self._validate_identity(genesis_incarnation)
        self._validate_epoch(genesis_epoch)
        self._db = sqlite3.connect(
            str(path), timeout=10, isolation_level=None, check_same_thread=False
        )
        self._db.execute("PRAGMA busy_timeout = 10000")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS authority_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                incarnation_id TEXT NOT NULL,
                epoch INTEGER NOT NULL CHECK(epoch >= 0),
                promotion_count INTEGER NOT NULL CHECK(promotion_count >= 0)
            );
            CREATE TABLE IF NOT EXISTS authority_genesis (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                incarnation_id TEXT NOT NULL,
                epoch INTEGER NOT NULL CHECK(epoch >= 0)
            );
            CREATE TABLE IF NOT EXISTS authority_promotions (
                request_id TEXT PRIMARY KEY,
                request_digest TEXT NOT NULL,
                previous_incarnation TEXT NOT NULL,
                previous_epoch INTEGER NOT NULL CHECK(previous_epoch >= 0),
                current_incarnation TEXT NOT NULL,
                current_epoch INTEGER NOT NULL CHECK(current_epoch >= 0),
                authorization_digest TEXT NOT NULL,
                sequence_no INTEGER NOT NULL UNIQUE CHECK(sequence_no >= 1)
            );
            """
        )
        promotion_columns = {
            row[1] for row in self._db.execute("PRAGMA table_info(authority_promotions)")
        }
        if "authorization_digest" not in promotion_columns:
            # Legacy rows cannot prove their original authorization input; the
            # empty sentinel is deliberately rejected by _verify_ledger().
            self._db.execute(
                "ALTER TABLE authority_promotions "
                "ADD COLUMN authorization_digest TEXT NOT NULL DEFAULT ''"
            )
        self._db.execute(
            """INSERT OR IGNORE INTO authority_genesis
               (singleton, incarnation_id, epoch) VALUES (1, ?, ?)""",
            (genesis_incarnation, genesis_epoch),
        )
        self._db.execute(
            """INSERT OR IGNORE INTO authority_state
               (singleton, incarnation_id, epoch, promotion_count)
               VALUES (1, ?, ?, 0)""",
            (genesis_incarnation, genesis_epoch),
        )
        self._verify_ledger()

    @staticmethod
    def _validate_identity(value: str) -> None:
        if not isinstance(value, str) or not value or not value.isascii():
            raise ValueError("authority_incarnation_required")

    @staticmethod
    def _validate_epoch(value: int) -> None:
        if type(value) is not int or value < 0:
            raise ValueError("authority_epoch_invalid")

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def read(self) -> AuthorityVersion:
        owns_transaction = not self._db.in_transaction
        if owns_transaction:
            self._db.execute("BEGIN")
        try:
            self._verify_ledger()
            row = self._db.execute(
                "SELECT incarnation_id, epoch FROM authority_state WHERE singleton = 1"
            ).fetchone()
            if row is None:
                raise AuthorityPromotionIntegrityError("authority_state_missing")
            result = AuthorityVersion(row[0], row[1])
            if owns_transaction:
                self._db.commit()
            return result
        except Exception:
            if owns_transaction and self._db.in_transaction:
                self._db.rollback()
            raise

    @staticmethod
    def _promotion_digest(
        request_id: str, before: AuthorityVersion, after: AuthorityVersion,
        authorization_digest: str,
    ) -> str:
        payload = {
            "request_id": request_id,
            "expected": [before.incarnation_id, before.epoch],
            "successor": [after.incarnation_id, after.epoch],
            "authorization_digest": authorization_digest,
        }
        return hashlib.sha256(_canonical(payload)).hexdigest()

    def _verify_ledger(self) -> None:
        state = self._db.execute(
            """SELECT incarnation_id, epoch, promotion_count
               FROM authority_state WHERE singleton = 1"""
        ).fetchone()
        if state is None:
            raise AuthorityPromotionIntegrityError("authority_state_missing")
        current = AuthorityVersion(state[0], state[1])
        try:
            self._validate_identity(current.incarnation_id)
            self._validate_epoch(current.epoch)
        except ValueError as exc:
            raise AuthorityPromotionIntegrityError("authority_state_invalid") from exc
        genesis_row = self._db.execute(
            "SELECT incarnation_id, epoch FROM authority_genesis WHERE singleton = 1"
        ).fetchone()
        if genesis_row is None:
            raise AuthorityPromotionIntegrityError("authority_genesis_missing")
        try:
            genesis = AuthorityVersion(genesis_row[0], genesis_row[1])
            self._validate_identity(genesis.incarnation_id)
            self._validate_epoch(genesis.epoch)
        except ValueError as exc:
            raise AuthorityPromotionIntegrityError("authority_genesis_invalid") from exc
        rows = self._db.execute(
            """SELECT request_id, request_digest, previous_incarnation,
                      previous_epoch, current_incarnation, current_epoch,
                      authorization_digest, sequence_no
               FROM authority_promotions ORDER BY sequence_no"""
        ).fetchall()
        if len(rows) != state[2]:
            raise AuthorityPromotionIntegrityError("promotion_count_mismatch")
        previous: AuthorityVersion = genesis
        for index, row in enumerate(rows, start=1):
            (request_id, digest, prev_inc, prev_epoch, next_inc, next_epoch,
             authorization_digest, sequence) = row
            if (
                not isinstance(request_id, str) or not request_id
                or not isinstance(digest, str) or len(digest) != 64
                or not isinstance(authorization_digest, str) or not authorization_digest
                or sequence != index
            ):
                raise AuthorityPromotionIntegrityError("promotion_row_invalid")
            before = AuthorityVersion(prev_inc, prev_epoch)
            after = AuthorityVersion(next_inc, next_epoch)
            try:
                self._validate_identity(before.incarnation_id)
                self._validate_epoch(before.epoch)
                self._validate_identity(after.incarnation_id)
                self._validate_epoch(after.epoch)
            except ValueError as exc:
                raise AuthorityPromotionIntegrityError("promotion_row_invalid") from exc
            if before != previous:
                raise AuthorityPromotionIntegrityError("promotion_chain_discontinuity")
            if digest != self._promotion_digest(
                request_id, before, after, authorization_digest
            ):
                raise AuthorityPromotionIntegrityError("promotion_request_digest_mismatch")
            if after.incarnation_id == before.incarnation_id or after.epoch <= before.epoch:
                raise AuthorityPromotionIntegrityError("promotion_successor_invalid")
            previous = after
        if previous != current:
            raise AuthorityPromotionIntegrityError("promotion_state_not_current")
        if not rows and state[2] != 0:
            raise AuthorityPromotionIntegrityError("promotion_count_mismatch")

    def promote(
        self, *, expected: AuthorityVersion, successor: AuthorityVersion,
        request_id: str, authorization_digest: str,
    ) -> PromotionReceipt:
        self._validate_identity(expected.incarnation_id)
        self._validate_epoch(expected.epoch)
        self._validate_identity(successor.incarnation_id)
        self._validate_epoch(successor.epoch)
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("promotion_request_id_required")
        if not isinstance(authorization_digest, str) or not authorization_digest:
            raise ValueError("promotion_authorization_digest_required")
        if successor.incarnation_id == expected.incarnation_id:
            raise AuthorityPromotionConflict("promotion_incarnation_must_change")
        if successor.epoch <= expected.epoch:
            raise AuthorityPromotionConflict("promotion_epoch_must_increase")
        digest = self._promotion_digest(
            request_id, expected, successor, authorization_digest
        )
        self._db.execute("BEGIN IMMEDIATE")
        try:
            # Re-check inside the write lock: the database may have been
            # modified after this witness instance was opened.
            self._verify_ledger()
            prior = self._db.execute(
                """SELECT request_digest, previous_incarnation, previous_epoch,
                          current_incarnation, current_epoch
                   FROM authority_promotions WHERE request_id = ?""",
                (request_id,),
            ).fetchone()
            if prior is not None:
                if prior[0] != digest:
                    raise AuthorityPromotionEquivocation("promotion_request_payload_mismatch")
                before = AuthorityVersion(prior[1], prior[2])
                after = AuthorityVersion(prior[3], prior[4])
                if before != expected or after != successor:
                    raise AuthorityPromotionIntegrityError("promotion_replay_result_mismatch")
                self._db.commit()
                return PromotionReceipt(request_id, before, after, digest, True)

            current = self.read()
            if current != expected:
                raise AuthorityPromotionConflict("promotion_expected_authority_mismatch")
            count = self._db.execute(
                "SELECT promotion_count FROM authority_state WHERE singleton = 1"
            ).fetchone()[0]
            self._db.execute(
                """UPDATE authority_state
                   SET incarnation_id = ?, epoch = ?, promotion_count = promotion_count + 1
                   WHERE singleton = 1""",
                (successor.incarnation_id, successor.epoch),
            )
            self._db.execute(
                """INSERT INTO authority_promotions
                   (request_id, request_digest, previous_incarnation, previous_epoch,
                    current_incarnation, current_epoch, authorization_digest, sequence_no)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (request_id, digest, expected.incarnation_id, expected.epoch,
                 successor.incarnation_id, successor.epoch, authorization_digest, count + 1),
            )
            self._db.commit()
            return PromotionReceipt(request_id, expected, successor, digest, False)
        except Exception:
            if self._db.in_transaction:
                self._db.rollback()
            raise
