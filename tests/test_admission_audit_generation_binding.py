"""Contract tests for generation-bound admission audit evidence."""
from __future__ import annotations

import sqlite3
import threading

import pytest

from benchmarks.prototype_admission_audit_generation_binding import (
    AuditUnavailable,
    admission_probe,
    connect,
    initialize,
    require_fresh_admission,
    run_full_audit,
    write_entry,
)


def test_admission_fails_before_first_successful_audit(tmp_path):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 2)
    with pytest.raises(AuditUnavailable, match="audit_never_succeeded"):
        admission_probe(database, now=10, max_age_seconds=30)


def test_audit_watermark_is_bound_to_the_scanned_generation(tmp_path):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 2)
    audit = run_full_audit(database, now=100)
    assert audit == {"generation": 0, "audited_rows": 2, "audited_at": 100}
    assert admission_probe(database, now=130, max_age_seconds=30) == 0
    with pytest.raises(AuditUnavailable, match="audit_stale"):
        admission_probe(database, now=131, max_age_seconds=30)


def test_any_legitimate_write_invalidates_prior_audit_evidence(tmp_path):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 2)
    run_full_audit(database, now=100)
    assert write_entry(database, 1, "changed") == 1
    with pytest.raises(AuditUnavailable, match="audit_generation_changed"):
        admission_probe(database, now=101, max_age_seconds=30)
    assert run_full_audit(database, now=102)["generation"] == 1
    assert admission_probe(database, now=103, max_age_seconds=30) == 1


def test_failed_full_audit_does_not_refresh_watermark(tmp_path):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 1)
    run_full_audit(database, now=100)
    with connect(database) as connection:
        connection.execute("UPDATE ledger_entry SET shadow_value = 'tampered' WHERE id = 1")
    with pytest.raises(AuditUnavailable, match="ledger_mismatch"):
        run_full_audit(database, now=101)
    with connect(database) as connection:
        row = connection.execute(
            "SELECT audited_generation, audited_at FROM admission_audit WHERE singleton = 1"
        ).fetchone()
    assert row == (0, 100)


def test_audit_writer_lock_prevents_interleaved_ledger_mutation(tmp_path):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 1)
    audit_connection = connect(database)
    writer_errors: list[str] = []
    started = threading.Event()

    def writer():
        started.set()
        try:
            write_entry(database, 1, "after-audit")
        except sqlite3.OperationalError as error:
            writer_errors.append(str(error))

    audit_connection.execute("BEGIN IMMEDIATE")
    generation = int(audit_connection.execute(
        "SELECT generation FROM ledger_generation WHERE singleton = 1"
    ).fetchone()[0])
    rows = audit_connection.execute(
        "SELECT id, primary_value, shadow_value FROM ledger_entry ORDER BY id"
    ).fetchall()
    assert all(row[1] == row[2] for row in rows)

    thread = threading.Thread(target=writer)
    thread.start()
    assert started.wait(timeout=2)
    thread.join(timeout=0.05)
    assert thread.is_alive()
    audit_connection.execute(
        "INSERT INTO admission_audit(singleton, audited_generation, audited_at, audited_rows) "
        "VALUES (1, ?, 200, ?)",
        (generation, len(rows)),
    )
    audit_connection.commit()
    audit_connection.close()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert writer_errors == []
    with pytest.raises(AuditUnavailable, match="audit_generation_changed"):
        admission_probe(database, now=201, max_age_seconds=30)


@pytest.mark.parametrize("now", [True, -1, 1.5, "100"])
def test_admission_rejects_invalid_clock_values(tmp_path, now):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 0)
    run_full_audit(database, now=100)
    with connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        with pytest.raises(ValueError, match="invalid_now"):
            require_fresh_admission(connection, now=now, max_age_seconds=30)
        connection.rollback()


def test_coherent_offline_rewrite_is_outside_generation_counter_threat_model(tmp_path):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 1)
    run_full_audit(database, now=100)
    # Deliberately bypass the legitimate write API and its generation bump.
    with connect(database) as connection:
        connection.execute(
            "UPDATE ledger_entry SET primary_value = 'x', shadow_value = 'x' WHERE id = 1"
        )
    # A DB-local counter is not an external trust anchor.
    assert admission_probe(database, now=101, max_age_seconds=30) == 0


def test_write_entry_rejects_non_string_value_with_type_error(tmp_path):
    database = tmp_path / "ledger.sqlite"
    initialize(database, 1)
    with pytest.raises(TypeError, match="value must be a string"):
        write_entry(database, 1, object())
