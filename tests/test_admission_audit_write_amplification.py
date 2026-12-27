"""Contract tests for strict SQLite audit-generation write amplification."""
import pytest

from benchmarks.prototype_admission_audit_write_amplification import (
    MAX_SQLITE_INTEGER,
    AuditUnavailable,
    _connect,
    admit,
    full_audit,
    initialize,
    inspect,
)


def test_first_admission_succeeds_but_advances_audited_generation(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    assert full_audit(path, now=100)["generation"] == 0
    assert admit(path, amount=5, now=101, max_age_seconds=60) == 1
    assert inspect(path) == {
        "generation": 1,
        "reservation_count": 1,
        "audited_generation": 0,
    }


def test_second_normal_admission_requires_another_full_audit(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    full_audit(path, now=100)
    admit(path, amount=5, now=101, max_age_seconds=60)
    with pytest.raises(AuditUnavailable, match="audit_generation_changed"):
        admit(path, amount=7, now=102, max_age_seconds=60)
    assert inspect(path)["reservation_count"] == 1
    full_audit(path, now=102)
    assert admit(path, amount=7, now=103, max_age_seconds=60) == 2
    assert inspect(path)["reservation_count"] == 2


def test_stale_or_future_audit_evidence_denies_without_mutation(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    full_audit(path, now=100)
    with pytest.raises(AuditUnavailable, match="audit_stale"):
        admit(path, amount=5, now=161, max_age_seconds=60)
    with pytest.raises(AuditUnavailable, match="audit_clock_regression"):
        admit(path, amount=5, now=99, max_age_seconds=60)
    assert inspect(path)["reservation_count"] == 0


def test_full_audit_rejects_shadow_mismatch_and_preserves_old_watermark(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    full_audit(path, now=100)
    connection = _connect(path)
    try:
        connection.execute("UPDATE shadow_usage SET total = 9 WHERE singleton = 1")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(AuditUnavailable, match="ledger_total_mismatch"):
        full_audit(path, now=101)
    assert inspect(path)["audited_generation"] == 0


def test_admission_failure_rolls_back_all_ledger_changes(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    full_audit(path, now=100)
    connection = _connect(path)
    try:
        connection.execute(
            "UPDATE ledger_generation SET generation = 1 WHERE singleton = 1"
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(AuditUnavailable, match="audit_generation_changed"):
        admit(path, amount=5, now=101, max_age_seconds=60)
    assert inspect(path)["generation"] == 1
    assert inspect(path)["reservation_count"] == 0


@pytest.mark.parametrize(
    "amount", [True, 0, -1, 1.5, "5", None, MAX_SQLITE_INTEGER + 1]
)
def test_amount_requires_positive_bounded_exact_integer(tmp_path, amount):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    full_audit(path, now=100)
    with pytest.raises(ValueError, match="invalid_amount"):
        admit(path, amount=amount, now=101, max_age_seconds=60)


@pytest.mark.parametrize("max_age", [True, 0, -1, 1.5, "60", None, MAX_SQLITE_INTEGER + 1])
def test_max_age_requires_positive_bounded_exact_integer(tmp_path, max_age):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    full_audit(path, now=100)
    with pytest.raises(ValueError, match="invalid_max_age"):
        admit(path, amount=1, now=101, max_age_seconds=max_age)


def test_shadow_total_overflow_denies_without_partial_reservation(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    connection = _connect(path)
    try:
        connection.execute(
            "INSERT INTO reservation(amount) VALUES (?)", (MAX_SQLITE_INTEGER,)
        )
        connection.execute(
            "UPDATE shadow_usage SET total = ? WHERE singleton = 1",
            (MAX_SQLITE_INTEGER,),
        )
        connection.commit()
    finally:
        connection.close()
    full_audit(path, now=100)
    with pytest.raises(AuditUnavailable, match="ledger_capacity_exceeded"):
        admit(path, amount=1, now=101, max_age_seconds=60)
    assert inspect(path) == {
        "generation": 0,
        "reservation_count": 1,
        "audited_generation": 0,
    }


def test_generation_overflow_denies_without_partial_reservation(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path)
    connection = _connect(path)
    try:
        connection.execute(
            "UPDATE ledger_generation SET generation = ? WHERE singleton = 1",
            (MAX_SQLITE_INTEGER,),
        )
        connection.commit()
    finally:
        connection.close()
    full_audit(path, now=100)
    with pytest.raises(AuditUnavailable, match="ledger_capacity_exceeded"):
        admit(path, amount=1, now=101, max_age_seconds=60)
    assert inspect(path) == {
        "generation": MAX_SQLITE_INTEGER,
        "reservation_count": 0,
        "audited_generation": MAX_SQLITE_INTEGER,
    }
