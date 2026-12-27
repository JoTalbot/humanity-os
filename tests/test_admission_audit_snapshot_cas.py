"""Contract tests for optimistic snapshot + generation-CAS audit evidence."""
import pytest

from benchmarks.prototype_admission_audit_snapshot_cas import (
    AuditRetryRequired,
    AuditUnavailable,
    admission_probe,
    audit_snapshot_then_persist,
    connect,
    initialize,
    write_entry,
)


def test_snapshot_audit_and_admission_round_trip(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path, 3)
    result = audit_snapshot_then_persist(path, now=100, batch_size=1)
    assert result == {"generation": 0, "audited_rows": 3, "audited_at": 100}
    assert admission_probe(path, now=160, max_age_seconds=60) == 0
    with pytest.raises(AuditUnavailable, match="audit_stale"):
        admission_probe(path, now=161, max_age_seconds=60)


def test_write_after_audit_invalidates_evidence(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path, 1)
    audit_snapshot_then_persist(path, now=100)
    assert write_entry(path, 1, "new") == 1
    with pytest.raises(AuditUnavailable, match="audit_generation_changed"):
        admission_probe(path, now=101, max_age_seconds=60)


def test_write_during_snapshot_scan_discards_audit_evidence(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path, 2)
    audit_snapshot_then_persist(path, now=90)

    def concurrent_writer():
        assert write_entry(path, 1, "concurrent") == 1

    with pytest.raises(AuditRetryRequired, match="generation_changed_during_scan"):
        audit_snapshot_then_persist(
            path, now=100, after_snapshot=concurrent_writer
        )
    # The previous successful watermark remains intact, not refreshed.
    db = connect(path)
    try:
        row = db.execute(
            "SELECT audited_generation, audited_at FROM admission_audit WHERE singleton=1"
        ).fetchone()
        assert row == (0, 90)
    finally:
        db.close()
    with pytest.raises(AuditUnavailable, match="audit_generation_changed"):
        admission_probe(path, now=101, max_age_seconds=60)


def test_failed_scan_does_not_refresh_watermark(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path, 1)
    audit_snapshot_then_persist(path, now=90)
    db = connect(path)
    try:
        db.execute(
            "UPDATE ledger_entry SET primary_value='x', shadow_value='different' WHERE id=1"
        )
    finally:
        db.close()
    with pytest.raises(AuditUnavailable, match="ledger_mismatch"):
        audit_snapshot_then_persist(path, now=100)
    db = connect(path)
    try:
        assert db.execute(
            "SELECT audited_generation, audited_at FROM admission_audit WHERE singleton=1"
        ).fetchone() == (0, 90)
    finally:
        db.close()


@pytest.mark.parametrize("value", [True, -1, 1.5, "1", None])
def test_clock_and_batch_validation_is_strict(tmp_path, value):
    path = tmp_path / "ledger.sqlite"
    initialize(path, 0)
    with pytest.raises(ValueError, match="invalid_now"):
        audit_snapshot_then_persist(path, now=value)
    with pytest.raises(ValueError, match="invalid_now"):
        admission_probe(path, now=value, max_age_seconds=10)
    with pytest.raises(ValueError, match="invalid_batch_size"):
        audit_snapshot_then_persist(path, now=1, batch_size=0)


def test_missing_generation_fails_closed(tmp_path):
    path = tmp_path / "ledger.sqlite"
    initialize(path, 0)
    db = connect(path)
    try:
        db.execute("DROP TABLE ledger_generation")
    finally:
        db.close()
    with pytest.raises(AuditUnavailable, match="generation_missing"):
        audit_snapshot_then_persist(path, now=1)
    with pytest.raises(AuditUnavailable, match="generation_missing"):
        admission_probe(path, now=1, max_age_seconds=60)
