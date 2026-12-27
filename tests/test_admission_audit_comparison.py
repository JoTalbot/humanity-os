"""Contract checks for the comparative admission audit experiment."""
import sqlite3
import time
from contextlib import closing

import pytest

from benchmarks import prototype_admission_audit_comparison as comparison
from benchmarks.prototype_admission_audit_comparison import run_comparison
from benchmarks.prototype_admission_audit_write_amplification import (
    AuditUnavailable as StrictAuditUnavailable,
)
from benchmarks.prototype_admission_audit_write_amplification import admit as strict_admit
from benchmarks.prototype_admission_audit_write_amplification import full_audit
from benchmarks.prototype_admission_audit_write_amplification import initialize as initialize_strict
from benchmarks.prototype_integrity_epoch_admission import AuditUnavailable as EpochAuditUnavailable
from benchmarks.prototype_integrity_epoch_admission import admit as epoch_admit
from benchmarks.prototype_integrity_epoch_admission import audit as epoch_audit
from benchmarks.prototype_integrity_epoch_admission import initialize as initialize_epoch


def test_comparison_smoke_preserves_requested_admission_count():
    result = run_comparison(requests=6, workers=1)
    strict, epoch, verified = result["results"]    strict, epoch, _ = result["results"]
    assert result["classification"] == "synthetic_research_only_not_production_evidence"
    assert strict["admitted"] == epoch["admitted"] == verified["admitted"] == 6
    assert strict["failures"] == epoch["failures"] == verified["failures"] == 0
    assert strict["full_audit_count"] == 6
    assert epoch["full_audit_count"] == verified["full_audit_count"] == 1
    assert strict["generation_reaudit_retry_count"] == 0
    assert strict["admission_latency_ms"]["p99"] >= 0
    assert epoch["admission_latency_ms"]["p99"] >= 0
    assert verified["admission_latency_ms"]["p99"] >= 0


def test_epoch_initial_audit_is_included_in_total_duration(monkeypatch):
    original_audit = comparison.epoch_audit

    def deliberately_slow_audit(*args, **kwargs):
        time.sleep(0.03)
        return original_audit(*args, **kwargs)

    monkeypatch.setattr(comparison, "epoch_audit", deliberately_slow_audit)
    result = run_comparison(requests=1, workers=1)
    epoch = result["results"][1]
    assert epoch["full_audit_duration_ms_total"] >= 25
    assert epoch["duration_seconds"] >= 0.025


def test_comparison_with_zero_retry_budget_completes_serial_workload():
    result = run_comparison(requests=3, workers=1, max_retries=0)
    strict, epoch = result["results"]
    assert strict["admitted"] == epoch["admitted"] == 3
    assert strict["failures"] == epoch["failures"] == 0
    assert strict["retry_count"] == epoch["retry_count"] == 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"requests": 0}, "requests must be between 1 and 1000"),
        ({"requests": 1001}, "requests must be between 1 and 1000"),
        ({"workers": 0}, "workers must be between 1 and 32"),
        ({"workers": 33}, "workers must be between 1 and 32"),
        ({"max_retries": -1}, "max_retries must be between 0 and 1000"),
        ({"max_retries": 1001}, "max_retries must be between 0 and 1000"),
        ({"requests": True}, "requests must be between 1 and 1000"),
        ({"workers": False}, "workers must be between 1 and 32"),
    ],
)
def test_comparison_rejects_out_of_range_and_boolean_counts(kwargs, message):
    with pytest.raises(ValueError, match=message):
        run_comparison(**kwargs)


def test_retry_count_includes_retries_from_exhausted_tasks(monkeypatch):
    def always_stale(*args, **kwargs):
        raise StrictAuditUnavailable("audit_generation_changed")

    monkeypatch.setattr(comparison, "strict_admit", always_stale)
    result = run_comparison(requests=1, workers=1, max_retries=2)
    strict, epoch = result["results"]
    assert strict["admitted"] == 0
    assert strict["failures"] == 1
    assert strict["retry_count"] == 2
    assert strict["generation_reaudit_retry_count"] == 2
    assert epoch["admitted"] == 1


def test_sqlite_busy_retry_is_counted_when_later_attempt_succeeds(monkeypatch):
    original_admit = comparison.strict_admit
    calls = 0

    def busy_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise sqlite3.OperationalError("database is locked")
        return original_admit(*args, **kwargs)

    monkeypatch.setattr(comparison, "strict_admit", busy_once)
    result = run_comparison(requests=1, workers=1, max_retries=1)
    strict, epoch = result["results"]
    assert strict["admitted"] == 1
    assert strict["failures"] == 0
    assert strict["retry_count"] == 1
    assert strict["sqlite_busy_retry_count"] == 1
    assert strict["sqlite_busy_failure_count"] == 0
    assert epoch["admitted"] == 1


def test_terminal_sqlite_busy_failure_keeps_retry_accounting(monkeypatch):
    def always_busy(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(comparison, "strict_admit", always_busy)
    result = run_comparison(requests=1, workers=1, max_retries=1)
    strict, epoch = result["results"]
    assert strict["admitted"] == 0
    assert strict["failures"] == 1
    assert strict["retry_count"] == 1
    assert strict["sqlite_busy_retry_count"] == 1
    assert strict["sqlite_busy_failure_count"] == 1
    assert "OperationalError:database is locked" in strict["failure_samples"]
    assert epoch["admitted"] == 1

def test_sqlite_busy_without_retry_budget_is_terminal_failure(monkeypatch):
    def always_busy(*args, **kwargs):
        raise sqlite3.OperationalError("database is busy")

    monkeypatch.setattr(comparison, "strict_admit", always_busy)
    result = run_comparison(requests=1, workers=1, max_retries=0)
    strict, epoch = result["results"]
    assert strict["admitted"] == 0
    assert strict["failures"] == 1
    assert strict["retry_count"] == 0
    assert strict["sqlite_busy_retry_count"] == 0
    assert strict["sqlite_busy_failure_count"] == 1
    assert epoch["admitted"] == 1

def test_direct_sql_bypass_is_not_hidden_by_integrity_epoch(tmp_path):
    path = tmp_path / "bypass.sqlite"
    initialize_epoch(path)
    epoch_audit(path, now=10)
    with closing(sqlite3.connect(path)) as db:
        db.execute("INSERT INTO reservations(amount, state) VALUES (7, 'held')")
        db.commit()
    # The epoch did not change, so the classified API still trusts its stale
    # aggregate; the subsequent full audit must detect the bypass.
    epoch_admit(path, amount=1, now=11, max_age_seconds=60, limit=100)
    try:
        epoch_audit(path, now=12)
    except EpochAuditUnavailable as error:
        assert str(error) == "aggregate_mismatch"
    else:
        raise AssertionError("direct SQL drift was not detected by full audit")


def test_strict_generation_requires_reaudit_after_each_reservation(tmp_path):
    path = tmp_path / "strict.sqlite"
    initialize_strict(path)
    full_audit(path, now=10)
    strict_admit(path, amount=1, now=11, max_age_seconds=60)
    try:
        strict_admit(path, amount=1, now=12, max_age_seconds=60)
    except StrictAuditUnavailable as error:
        assert str(error) == "audit_generation_changed"
    else:
        raise AssertionError("strict generation unexpectedly admitted stale audit")
