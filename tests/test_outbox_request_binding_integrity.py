"""Integrity regressions for the journal's pre-dispatch request binding."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from research_prototypes.outbox_durable_attempt_journal import SQLiteAttemptJournal

KEY = b"request-binding-integrity-test-key"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


def _seed(path: Path, *, key: bytes = KEY) -> None:
    with SQLiteAttemptJournal(path, signing_key=key) as journal:
        journal.create_operation("operation-1", "same-key", "scope-a")


def test_request_binding_survives_reopen_and_rejects_changed_payload(
    tmp_path: Path,
) -> None:
    database = tmp_path / "binding.sqlite"
    _seed(database)
    with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
        journal.bind_request_digest("operation-1", DIGEST_A)

    with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
        journal.bind_request_digest("operation-1", DIGEST_A)
        with pytest.raises(ValueError, match="request_payload_mismatch"):
            journal.bind_request_digest("operation-1", DIGEST_B)
        history = journal.load_history("operation-1")

    assert history.valid
    assert history.attempt_count == 0


def test_tampered_request_digest_is_rejected_before_attempt_prepare(
    tmp_path: Path,
) -> None:
    database = tmp_path / "tampered-digest.sqlite"
    _seed(database)
    with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
        journal.bind_request_digest("operation-1", DIGEST_A)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE outbox_attempt_request_bindings
            SET request_digest = ?
            WHERE operation_id = ?
            """,
            (DIGEST_B, "operation-1"),
        )

    with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
        with pytest.raises(ValueError, match="request_binding_authentication_failed"):
            journal.bind_request_digest("operation-1", DIGEST_B)
        history = journal.load_history("operation-1")

    assert history.valid
    assert history.attempt_count == 0
    assert history.records == ()


def test_request_binding_cannot_be_verified_with_another_signing_key(
    tmp_path: Path,
) -> None:
    database = tmp_path / "wrong-key.sqlite"
    _seed(database)
    with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
        journal.bind_request_digest("operation-1", DIGEST_A)

    with SQLiteAttemptJournal(database, signing_key=b"different-signing-key") as journal:
        with pytest.raises(ValueError, match="request_binding_authentication_failed"):
            journal.bind_request_digest("operation-1", DIGEST_A)
        history = journal.load_history("operation-1")

    assert history.valid
    assert history.attempt_count == 0
