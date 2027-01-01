"""Synthetic SQLite attempt journal with an independently supplied recovery anchor.

Research-only: this module does not implement production persistence, fsync policy,
key management, provider calls, or delivery authorization.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import json
import sqlite3
from typing import Any


GENESIS = "0" * 64


@dataclass(frozen=True)
class JournalAnchor:
    """Expected committed journal head, supplied by a separate durable authority."""

    attempt_count: int
    head_digest: str


@dataclass(frozen=True)
class Verification:
    valid: bool
    state: str
    observed_count: int
    observed_head: str


class SimulatedCrash(RuntimeError):
    """Fault-injection stop at a named transaction boundary."""


def connect(path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS attempts (
            attempt_index INTEGER PRIMARY KEY,
            payload TEXT NOT NULL,
            previous_digest TEXT NOT NULL,
            digest TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS journal_state (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            attempt_count INTEGER NOT NULL CHECK (attempt_count >= 0),
            head_digest TEXT NOT NULL
        );
        INSERT OR IGNORE INTO journal_state(singleton, attempt_count, head_digest)
        VALUES (1, 0, '0000000000000000000000000000000000000000000000000000000000000000');
        """
    )


def _canonical_payload(attempt: Mapping[str, Any]) -> str:
    return json.dumps(dict(attempt), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _record_digest(index: int, payload: str, previous_digest: str) -> str:
    material = f"{index}:{previous_digest}:{payload}".encode()
    return hashlib.sha256(material).hexdigest()


def verify(connection: sqlite3.Connection, anchor: JournalAnchor) -> Verification:
    """Verify contiguous rows, their hash chain, SQLite head, and external anchor."""
    rows = connection.execute(
        "SELECT attempt_index, payload, previous_digest, digest "
        "FROM attempts ORDER BY attempt_index"
    ).fetchall()
    previous = GENESIS
    for expected_index, (index, payload, stored_previous, stored_digest) in enumerate(rows):
        if index != expected_index or stored_previous != previous:
            return Verification(False, "journal_sequence_invalid", len(rows), previous)
        calculated = _record_digest(index, payload, previous)
        if calculated != stored_digest:
            return Verification(False, "journal_digest_invalid", len(rows), previous)
        previous = stored_digest

    state = connection.execute(
        "SELECT attempt_count, head_digest FROM journal_state WHERE singleton = 1"
    ).fetchone()
    if state is None or state != (len(rows), previous):
        return Verification(False, "sqlite_head_mismatch", len(rows), previous)
    if anchor.attempt_count != len(rows) or anchor.head_digest != previous:
        return Verification(False, "external_anchor_mismatch", len(rows), previous)
    return Verification(True, "verified", len(rows), previous)


def append_attempt(
    connection: sqlite3.Connection,
    anchor: JournalAnchor,
    attempt: Mapping[str, Any],
    *,
    crash_at: str | None = None,
) -> JournalAnchor:
    """Append one row atomically; return a candidate anchor only after commit.

    The caller must publish the returned anchor to an independent durable
    authority before treating the new journal head as recoverable.
    """
    current = verify(connection, anchor)
    if not current.valid:
        raise ValueError(f"journal is not verified: {current.state}")
    payload = _canonical_payload(attempt)
    index = current.observed_count
    previous = current.observed_head
    digest = _record_digest(index, payload, previous)

    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            "INSERT INTO attempts(attempt_index, payload, previous_digest, digest) "
            "VALUES (?, ?, ?, ?)",
            (index, payload, previous, digest),
        )
        if crash_at == "after_insert":
            raise SimulatedCrash("crash before SQLite transaction commit")
        connection.execute(
            "UPDATE journal_state SET attempt_count = ?, head_digest = ? WHERE singleton = 1",
            (index + 1, digest),
        )
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise

    candidate = JournalAnchor(index + 1, digest)
    if crash_at == "after_commit":
        raise SimulatedCrash("crash after SQLite commit, before external anchor publication")
    return candidate
