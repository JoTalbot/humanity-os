"""Research-only SQLite probe for durable witness idempotency boundaries.

SQLite is a local transactional stand-in, not a distributed quorum or
independently protected monotonic trust root. The probe demonstrates that
registration receipts and witness-operation fingerprints must be committed
atomically with their corresponding state changes to make lost acknowledgments
safe to retry.
"""
from __future__ import annotations

import sqlite3


def re_fullmatch_sha256(value: str) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        char in "0123456789abcdef" for char in value
    )


def initialize(connection: sqlite3.Connection) -> None:
    """Initialize the probe with explicit local SQLite durability settings.

    DELETE journaling and FULL synchronous are a conservative single-file
    research baseline; they do not protect against restoring an older image,
    broken storage guarantees, or loss of an independent authority.
    """
    connection.execute("PRAGMA journal_mode = DELETE")
    connection.execute("PRAGMA synchronous = FULL")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS witness_state ("
        "singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
        "revision INTEGER NOT NULL, digest TEXT NOT NULL, "
        "fencing_epoch INTEGER NOT NULL)"
    )
    connection.execute(
        "INSERT OR IGNORE INTO witness_state VALUES (1, 0, ?, 0)",
        ("0" * 64,),
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS epoch_registrations ("
        "registration_id TEXT PRIMARY KEY, epoch INTEGER NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS witness_operations ("
        "operation_id TEXT PRIMARY KEY, expected_revision INTEGER NOT NULL, "
        "expected_digest TEXT NOT NULL, target_revision INTEGER NOT NULL, target_digest TEXT NOT NULL, "
        "fencing_epoch INTEGER NOT NULL)"
    )
    connection.commit()


def register_epoch(
    connection: sqlite3.Connection, registration_id: str, epoch: int
) -> str:
    """Atomically persist epoch and idempotency receipt in one local transaction."""
    if (
        not isinstance(registration_id, str)
        or not registration_id
        or type(epoch) is not int
        or epoch < 0
    ):
        raise ValueError("invalid epoch registration")
    connection.execute("BEGIN IMMEDIATE")
    try:
        prior = connection.execute(
            "SELECT epoch FROM epoch_registrations WHERE registration_id = ?",
            (registration_id,),
        ).fetchone()
        if prior is not None:
            connection.rollback()
            return (
                "epoch_already_registered"
                if prior[0] == epoch
                else "fail_closed_registration_id_conflict"
            )
        current = connection.execute(
            "SELECT fencing_epoch FROM witness_state WHERE singleton = 1"
        ).fetchone()[0]
        if epoch <= current:
            connection.rollback()
            return "fail_closed_nonmonotonic_fencing_epoch"
        connection.execute(
            "UPDATE witness_state SET fencing_epoch = ? WHERE singleton = 1",
            (epoch,),
        )
        connection.execute(
            "INSERT INTO epoch_registrations VALUES (?, ?)",
            (registration_id, epoch),
        )
        connection.commit()
        return "fencing_epoch_registered"
    except BaseException:
        connection.rollback()
        raise


def advance(
    connection: sqlite3.Connection,
    *,
    operation_id: str,
    expected_revision: int,
    expected_digest: str,
    target_revision: int,
    target_digest: str,
    fencing_epoch: int,
) -> str:
    """Atomically persist CAS result and retry fingerprint in one transaction."""
    if (
        not isinstance(operation_id, str)
        or not operation_id
        or type(expected_revision) is not int
        or expected_revision < 0
        or not re_fullmatch_sha256(expected_digest)
        or type(target_revision) is not int
        or target_revision != expected_revision + 1
        or type(fencing_epoch) is not int
        or fencing_epoch < 0
        or not isinstance(target_digest, str)
        or re_fullmatch_sha256(target_digest) is False
    ):
        raise ValueError("invalid witness operation")
    fingerprint = (
        expected_revision, expected_digest, target_revision, target_digest, fencing_epoch
    )
    connection.execute("BEGIN IMMEDIATE")
    try:
        prior = connection.execute(
            "SELECT expected_revision, expected_digest, target_revision, target_digest, fencing_epoch "
            "FROM witness_operations WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        if prior is not None:
            connection.rollback()
            return (
                "witness_already_committed"
                if prior == fingerprint
                else "fail_closed_operation_id_conflict"
            )
        current = connection.execute(
            "SELECT revision, fencing_epoch FROM witness_state WHERE singleton = 1"
        ).fetchone()
        if fencing_epoch != current[1]:
            connection.rollback()
            return "fail_closed_stale_or_unregistered_fencing_epoch"
        if expected_revision != current[0] or expected_digest != connection.execute(
            "SELECT digest FROM witness_state WHERE singleton = 1"
        ).fetchone()[0]:
            connection.rollback()
            return "fail_closed_stale_predecessor"
        connection.execute(
            "INSERT INTO witness_operations VALUES (?, ?, ?, ?, ?, ?)",
            (operation_id, *fingerprint),
        )
        connection.execute(
            "UPDATE witness_state SET revision = ?, digest = ? WHERE singleton = 1",
            (target_revision, target_digest),
        )
        connection.commit()
        return "witness_advanced"
    except BaseException:
        connection.rollback()
        raise
