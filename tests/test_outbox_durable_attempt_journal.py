"""Crash and integrity tests for the SQLite Outbox attempt-journal prototype."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from research_prototypes.outbox_bound_evidence_finality import (
    _digest,
    classify_negative_lookup,
)
from research_prototypes.outbox_durable_attempt_journal import SQLiteAttemptJournal

KEY = b"durable-attempt-journal-test-key"


def _open(path: Path, **kwargs) -> SQLiteAttemptJournal:
    return SQLiteAttemptJournal(path, signing_key=KEY, **kwargs)


def _append(journal: SQLiteAttemptJournal, *, index_time: int) -> None:
    journal.append_attempt(
        operation_id="operation-1",
        capability_revision=f"revision-{index_time}",
        transmitted_at_lower_epoch_seconds=index_time,
        transmitted_at_upper_epoch_seconds=index_time + 1,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
    )


def _seed(path: Path, count: int = 2) -> None:
    with _open(path) as journal:
        journal.create_operation("operation-1", "same-key", "scope-a")
        for index in range(count):
            _append(journal, index_time=100 + index * 20)


def test_attempt_history_and_count_head_survive_reopen(tmp_path: Path) -> None:
    database = tmp_path / "attempts.sqlite"
    _seed(database)
    with _open(database) as journal:
        history = journal.load_history("operation-1")

    assert history.valid
    assert history.reason == "verified"
    assert history.attempt_count == 2
    assert len(history.records) == 2
    assert history.records[0].idempotency_key == "same-key"
    assert history.chain_head == _digest(history.records[-1])

    decision = classify_negative_lookup(
        history.records,
        signing_key=KEY,
        expected_operation_id="operation-1",
        expected_idempotency_key="same-key",
        expected_scope_fingerprint="scope-a",
        expected_attempt_count=history.attempt_count,
        expected_chain_head=history.chain_head,
        lookup_time_lower_epoch_seconds=160,
        lookup_time_upper_epoch_seconds=161,
        minimum_receipt_retention_seconds=100,
    )
    assert decision.state == "proven_not_applied"
    assert decision.may_replay_same_key


def test_empty_history_is_a_valid_durable_state(tmp_path: Path) -> None:
    with _open(tmp_path / "empty.sqlite") as journal:
        journal.create_operation("operation-1", "same-key", "scope-a")
        history = journal.load_history("operation-1")
    assert history.valid
    assert history.reason == "empty_history"
    assert history.attempt_count == 0
    assert history.records == ()


def test_sqlite_profile_uses_wal_and_full_synchronous(tmp_path: Path) -> None:
    with _open(tmp_path / "profile.sqlite") as journal:
        mode = journal._connection.execute("PRAGMA journal_mode").fetchone()[0]
        synchronous = journal._connection.execute("PRAGMA synchronous").fetchone()[0]
    assert mode.lower() == "wal"
    assert synchronous == 2  # SQLITE synchronous=FULL


def test_truncated_attempt_rows_fail_against_persisted_count_and_head(
    tmp_path: Path,
) -> None:
    database = tmp_path / "truncated.sqlite"
    _seed(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM outbox_attempt_records "
            "WHERE operation_id = ? AND attempt_index = 0",
            ("operation-1",),
        )
    with _open(database) as journal:
        history = journal.load_history("operation-1")
    assert not history.valid
    assert history.reason == "attempt_count_mismatch"


def test_tampered_record_fails_authentication_even_if_row_digest_is_rewritten(
    tmp_path: Path,
) -> None:
    database = tmp_path / "tampered.sqlite"
    _seed(database, count=1)
    with _open(database) as journal:
        history = journal.load_history("operation-1")
    altered = replace(
        history.records[0],
        transmitted_at_upper_epoch_seconds=(
            history.records[0].transmitted_at_upper_epoch_seconds + 1
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE outbox_attempt_records
            SET record_json = ?, record_digest = ?
            WHERE operation_id = ? AND attempt_index = 0
            """,
            (
                json.dumps(asdict(altered), sort_keys=True, separators=(",", ":")),
                _digest(altered),
                "operation-1",
            ),
        )
    with _open(database) as journal:
        checked = journal.load_history("operation-1")
    assert not checked.valid
    assert checked.reason == "attempt_authentication_failed"


@pytest.mark.parametrize("authenticator", [None, "not-ascii-é"])
def test_malformed_authenticator_fails_closed_without_raising(
    tmp_path: Path, authenticator: str | None
) -> None:
    database = tmp_path / "malformed-authenticator.sqlite"
    _seed(database, count=1)
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """
            SELECT record_json FROM outbox_attempt_records
            WHERE operation_id = ? AND attempt_index = 0
            """,
            ("operation-1",),
        ).fetchone()
        values = json.loads(row[0])
        values["authenticator"] = authenticator
        connection.execute(
            """
            UPDATE outbox_attempt_records SET record_json = ?
            WHERE operation_id = ? AND attempt_index = 0
            """,
            (
                json.dumps(values, sort_keys=True, separators=(",", ":")),
                "operation-1",
            ),
        )

    with _open(database) as journal:
        history = journal.load_history("operation-1")

    assert not history.valid
    assert history.reason == "attempt_record_invalid"
    assert history.records == ()


def test_coordinated_database_rollback_is_not_detected_without_external_anchor(
    tmp_path: Path,
) -> None:
    database = tmp_path / "rollback.sqlite"
    _seed(database)
    with _open(database) as journal:
        history = journal.load_history("operation-1")
    first = history.records[0]
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM outbox_attempt_records "
            "WHERE operation_id = ? AND attempt_index = 1",
            ("operation-1",),
        )
        connection.execute(
            """
            UPDATE outbox_attempt_operations
            SET attempt_count = 1, chain_head = ?
            WHERE operation_id = ?
            """,
            (_digest(first), "operation-1"),
        )
    with _open(database) as journal:
        rolled_back = journal.load_history("operation-1")
    # The DB's own count/head were rolled back with its records. An external,
    # independently retained anchor is required to detect this attack.
    assert rolled_back.valid
    assert rolled_back.attempt_count == 1


@pytest.mark.parametrize(
    ("failpoint", "exit_code", "expected_count", "expected_reason"),
    [
        ("after_record_insert", 71, 0, "empty_history"),
        ("after_head_update", 72, 0, "empty_history"),
        ("after_commit", 73, 1, "verified"),
    ],
)
def test_process_exit_at_transaction_boundaries_recovers_atomically(
    tmp_path: Path,
    failpoint: str,
    exit_code: int,
    expected_count: int,
    expected_reason: str,
) -> None:
    database = tmp_path / f"{failpoint}.sqlite"
    _seed(database, count=0)
    script = r'''
import os
import sys
from research_prototypes.outbox_durable_attempt_journal import SQLiteAttemptJournal

database, point, code = sys.argv[1], sys.argv[2], int(sys.argv[3])
def stop(name):
    if name == point:
        os._exit(code)

journal = SQLiteAttemptJournal(database, signing_key=b"durable-attempt-journal-test-key", failpoint=stop)
journal.append_attempt(
    operation_id="operation-1",
    capability_revision="revision-crash",
    transmitted_at_lower_epoch_seconds=100,
    transmitted_at_upper_epoch_seconds=101,
    max_inflight_commit_delay_seconds=5,
    max_replication_lag_seconds=3,
    clock_uncertainty_seconds=1,
    safety_margin_seconds=1,
)
os._exit(99)
'''
    completed = subprocess.run(
        [sys.executable, "-c", script, str(database), failpoint, str(exit_code)],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
    )
    assert completed.returncode == exit_code

    with _open(database) as journal:
        recovered = journal.load_history("operation-1")
    assert recovered.valid
    assert recovered.attempt_count == expected_count
    assert recovered.reason == expected_reason


def test_concurrent_process_local_connections_serialize_attempt_indexes(
    tmp_path: Path,
) -> None:
    database = tmp_path / "concurrent.sqlite"
    with _open(database) as journal:
        journal.create_operation("operation-1", "same-key", "scope-a")

    def append_one(timestamp: int) -> None:
        with _open(database) as journal:
            _append(journal, index_time=timestamp)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(append_one, (100, 100)))

    with _open(database) as journal:
        history = journal.load_history("operation-1")
    # Both concurrent senders supplied the same closed interval. The journal
    # correctly allocates unique indexes, but the resulting chain cannot prove
    # temporal order and must remain invalid for replay/finality decisions.
    assert not history.valid
    assert history.reason == "attempt_time_interval_overlap"
    assert history.attempt_count == 2
    assert [record.attempt_index for record in history.records] == [0, 1]


def test_later_retry_blocks_negative_finality_until_its_own_age_bound(
    tmp_path: Path,
) -> None:
    database = tmp_path / "later-retry.sqlite"
    with _open(database) as journal:
        journal.create_operation("operation-1", "same-key", "scope-a")
        _append(journal, index_time=100)
        _append(journal, index_time=111)
        history = journal.load_history("operation-1")

    assert history.valid
    # The first attempt is already older than its 10-second evidence bound,
    # but the retry's [111, 112] send interval is not. A lookup at t=113 is
    # strictly after the closed send interval but still inside its evidence bound.
    early = classify_negative_lookup(
        history.records,
        signing_key=KEY,
        expected_operation_id="operation-1",
        expected_idempotency_key="same-key",
        expected_scope_fingerprint="scope-a",
        expected_attempt_count=history.attempt_count,
        expected_chain_head=history.chain_head,
        lookup_time_lower_epoch_seconds=113,
        lookup_time_upper_epoch_seconds=113,
        minimum_receipt_retention_seconds=60,
    )
    assert early.state == "negative_not_final"
    assert not early.may_replay_same_key
    assert early.blocking_attempt_indexes == (1,)
    assert early.remaining_wait_seconds == 9

    # Once the latest attempt itself reaches its required age, the negative
    # result can become final (retention has not yet expired).
    final = classify_negative_lookup(
        history.records,
        signing_key=KEY,
        expected_operation_id="operation-1",
        expected_idempotency_key="same-key",
        expected_scope_fingerprint="scope-a",
        expected_attempt_count=history.attempt_count,
        expected_chain_head=history.chain_head,
        lookup_time_lower_epoch_seconds=122,
        lookup_time_upper_epoch_seconds=122,
        minimum_receipt_retention_seconds=60,
    )
    assert final.state == "proven_not_applied"
    assert final.may_replay_same_key


def _append_from_process(arguments: tuple[str, int]) -> None:
    database, timestamp = arguments
    with _open(Path(database)) as journal:
        _append(journal, index_time=timestamp)


def test_independent_processes_serialize_attempt_indexes(tmp_path: Path) -> None:
    """Separate OS processes must not allocate the same durable attempt index."""
    from concurrent.futures import ProcessPoolExecutor

    database = tmp_path / "multiprocess.sqlite"
    with _open(database) as journal:
        journal.create_operation("operation-1", "same-key", "scope-a")

    # Process scheduling determines append order, so these concurrent writers
    # deliberately use the same time interval. This isolates the property under
    # test (unique, contiguous durable indexes) from an unrelated clock-order
    # assumption. Chronological timestamp ordering is covered separately.
    arguments = [(str(database), 100) for _ in range(8)]
    with ProcessPoolExecutor(max_workers=4) as pool:
        list(pool.map(_append_from_process, arguments))

    with _open(database) as journal:
        history = journal.load_history("operation-1")

    # The concurrent writers deliberately reuse one closed timestamp interval.
    # CAS guarantees unique contiguous indexes, but overlapping send evidence
    # correctly prevents this chain from supporting finality or replay.
    assert not history.valid
    assert history.reason == "attempt_time_interval_overlap"
    assert history.attempt_count == len(arguments)
    assert [record.attempt_index for record in history.records] == list(range(8))
    assert len({record.previous_digest for record in history.records[1:]}) == 7
