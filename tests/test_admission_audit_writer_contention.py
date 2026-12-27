"""Concurrency contract tests for the admission-audit writer lock probe."""
from __future__ import annotations

import pytest

from benchmarks.probe_admission_audit_writer_contention import run_probe


def test_wal_reader_remains_available_while_audit_holds_writer_lock():
    result = run_probe(rows=25, hold_ms=150, busy_timeout_ms=20)

    assert result["audited_rows"] == 25
    assert result["reader_rows"] == 25
    assert result["writer_outcome"] == "busy"
    assert result["writer_wait_ms"] >= 10


def test_writer_waits_for_audit_when_busy_timeout_covers_lock_duration():
    result = run_probe(rows=25, hold_ms=150, busy_timeout_ms=1_000)

    assert result["audited_rows"] == 25
    assert result["reader_rows"] == 25
    assert result["writer_outcome"] == "committed"
    assert result["writer_wait_ms"] >= 100


@pytest.mark.parametrize(
    ("rows", "hold_ms", "busy_timeout_ms"),
    [
        (0, 0, 1),
        (1, -1, 1),
        (1, 0, 0),
        (True, 0, 1),
        (1, 5_001, 1),
        (1, 0, 10_001),
    ],
)
def test_probe_rejects_invalid_options(rows, hold_ms, busy_timeout_ms):
    with pytest.raises(ValueError):
        run_probe(rows=rows, hold_ms=hold_ms, busy_timeout_ms=busy_timeout_ms)
