"""Contract tests for the integrity-epoch quota admission model."""
import sqlite3

import pytest

from benchmarks.prototype_integrity_epoch_admission import (
    AuditUnavailable,
    administrative_repair,
    admit,
    audit,
    initialize,
    inspect,
    transition,
)


def test_multiple_ordinary_admissions_share_one_audit_epoch(tmp_path):
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    assert audit(path, now=100) == 0
    first = admit(path, amount=4, now=101, max_age_seconds=60, limit=10)
    second = admit(path, amount=5, now=102, max_age_seconds=60, limit=10)
    assert first != second
    assert inspect(path) == {
        "integrity_epoch": 0, "audited_epoch": 0, "usage": 9, "source_total": 9
    }


def test_quota_limit_remains_enforced_inside_admission_transaction(tmp_path):
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    audit(path, now=100)
    admit(path, amount=7, now=101, max_age_seconds=60, limit=10)
    with pytest.raises(ValueError, match="quota_exceeded"):
        admit(path, amount=4, now=102, max_age_seconds=60, limit=10)
    assert inspect(path)["usage"] == 7


def test_classified_state_transitions_preserve_aggregate_without_epoch_bump(tmp_path):
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    audit(path, now=100)
    reservation = admit(path, amount=6, now=101, max_age_seconds=60, limit=10)
    transition(path, reservation, expected="held", target="committed")
    transition(path, reservation, expected="committed", target="released")
    assert inspect(path) == {
        "integrity_epoch": 0, "audited_epoch": 0, "usage": 0, "source_total": 0
    }


def test_administrative_repair_invalidates_audit_until_reaudited(tmp_path):
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    audit(path, now=100)
    administrative_repair(path, corrected_total=0)
    with pytest.raises(AuditUnavailable, match="audit_epoch_changed"):
        admit(path, amount=1, now=101, max_age_seconds=60, limit=10)
    assert audit(path, now=102) == 1
    admit(path, amount=1, now=103, max_age_seconds=60, limit=10)


def test_audit_detects_direct_sql_write_outside_the_classified_api(tmp_path):
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    audit(path, now=100)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO reservations(amount, state) VALUES (3, 'held')")
    with pytest.raises(AuditUnavailable, match="aggregate_mismatch"):
        audit(path, now=101)
    assert inspect(path)["integrity_epoch"] == 0


def test_invalid_transition_does_not_mutate_ledger(tmp_path):
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    audit(path, now=100)
    reservation = admit(path, amount=2, now=101, max_age_seconds=60, limit=10)
    with pytest.raises(ValueError, match="invalid_transition"):
        transition(path, reservation, expected="held", target="released")
    assert inspect(path)["usage"] == 2


def test_direct_sql_aggregate_undercount_can_overadmit_before_audit(tmp_path):
    """Expose the epoch model's privileged-writer trust boundary concretely."""
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    audit(path, now=100)
    admit(path, amount=7, now=101, max_age_seconds=60, limit=10)

    # A writer outside the classified API changes only the derived aggregate.
    # The structural epoch and audit watermark remain equal, so admission
    # trusts the forged low total and exceeds the source-of-truth quota.
    with sqlite3.connect(path) as db:
        db.execute("UPDATE usage SET total = 0 WHERE singleton = 1")

    admit(path, amount=4, now=102, max_age_seconds=60, limit=10)
    state = inspect(path)
    assert state["integrity_epoch"] == state["audited_epoch"] == 0
    assert state["usage"] == 4
    assert state["source_total"] == 11

    with pytest.raises(AuditUnavailable, match="aggregate_mismatch"):
        audit(path, now=103)


def test_source_verified_admission_rejects_aggregate_undercount(tmp_path):
    """The O(n) alternative fails closed before quota can be exceeded."""
    path = tmp_path / "epoch.sqlite"
    initialize(path)
    audit(path, now=100)
    admit(path, amount=7, now=101, max_age_seconds=60, limit=10)

    with sqlite3.connect(path) as db:
        db.execute("UPDATE usage SET total = 0 WHERE singleton = 1")

    with pytest.raises(AuditUnavailable, match="aggregate_mismatch"):
        from benchmarks.prototype_integrity_epoch_admission import admit_verified

        admit_verified(
            path, amount=4, now=102, max_age_seconds=60, limit=10
        )

    state = inspect(path)
    assert state["integrity_epoch"] == state["audited_epoch"] == 0
    assert state["usage"] == 0
    assert state["source_total"] == 7
