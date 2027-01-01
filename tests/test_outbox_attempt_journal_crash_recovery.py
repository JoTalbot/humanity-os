"""Fault-injection tests for the synthetic Outbox attempt journal."""
import sqlite3

import pytest

from research_prototypes.outbox_attempt_journal_crash_recovery import (
    JournalAnchor,
    SimulatedCrash,
    append_attempt,
    connect,
    initialize,
    verify,
)


def fresh(path):
    db = connect(str(path))
    initialize(db)
    return db, JournalAnchor(0, "0" * 64)


def test_crash_before_commit_rolls_back_insert_and_head(tmp_path):
    path = tmp_path / "journal.sqlite"
    db, anchor = fresh(path)
    with pytest.raises(SimulatedCrash, match="before SQLite"):
        append_attempt(db, anchor, {"attempt_id": "a1"}, crash_at="after_insert")
    db.close()

    reopened = connect(str(path))
    assert verify(reopened, anchor).state == "verified"
    assert reopened.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0
    reopened.close()


def test_crash_after_commit_before_external_anchor_fails_closed(tmp_path):
    path = tmp_path / "journal.sqlite"
    db, old_anchor = fresh(path)
    with pytest.raises(SimulatedCrash, match="before external anchor"):
        append_attempt(db, old_anchor, {"attempt_id": "a1"}, crash_at="after_commit")
    db.close()

    reopened = connect(str(path))
    result = verify(reopened, old_anchor)
    assert not result.valid
    assert result.state == "external_anchor_mismatch"
    with pytest.raises(ValueError, match="external_anchor_mismatch"):
        append_attempt(reopened, old_anchor, {"attempt_id": "a2"})
    reopened.close()


def test_published_anchor_allows_recovery_and_next_append(tmp_path):
    path = tmp_path / "journal.sqlite"
    db, anchor = fresh(path)
    anchor = append_attempt(db, anchor, {"attempt_id": "a1"})
    db.close()

    reopened = connect(str(path))
    assert verify(reopened, anchor).state == "verified"
    next_anchor = append_attempt(reopened, anchor, {"attempt_id": "a2"})
    assert verify(reopened, next_anchor).state == "verified"
    reopened.close()


def test_truncated_journal_is_detected_against_sqlite_head_and_anchor(tmp_path):
    path = tmp_path / "journal.sqlite"
    db, anchor = fresh(path)
    anchor = append_attempt(db, anchor, {"attempt_id": "a1"})
    anchor = append_attempt(db, anchor, {"attempt_id": "a2"})
    db.execute("DELETE FROM attempts WHERE attempt_index = 1")
    result = verify(db, anchor)
    assert not result.valid
    assert result.state == "journal_sequence_invalid"
    db.close()


def test_tampered_payload_is_detected_on_reopen(tmp_path):
    path = tmp_path / "journal.sqlite"
    db, anchor = fresh(path)
    anchor = append_attempt(db, anchor, {"attempt_id": "a1"})
    db.execute("UPDATE attempts SET payload = '{\"attempt_id\":\"forged\"}' WHERE attempt_index = 0")
    result = verify(db, anchor)
    assert not result.valid
    assert result.state == "journal_digest_invalid"
    db.close()


def test_old_anchor_cannot_be_used_to_append_after_successful_commit(tmp_path):
    path = tmp_path / "journal.sqlite"
    db, old_anchor = fresh(path)
    new_anchor = append_attempt(db, old_anchor, {"attempt_id": "a1"})
    assert new_anchor != old_anchor
    with pytest.raises(ValueError, match="external_anchor_mismatch"):
        append_attempt(db, old_anchor, {"attempt_id": "a2"})
    db.close()
