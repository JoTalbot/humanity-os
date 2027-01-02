"""Restart, CAS, and request-ledger tests for SQLiteFakeWitness."""
from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from research_prototypes.outbox_sqlite_witness import (
    SQLiteFakeWitness,
    WitnessConflict,
    WitnessIntegrityError,
    WitnessRequestEquivocation,
    WitnessTuple,
)


def _next(previous: WitnessTuple, *, head: str) -> WitnessTuple:
    return WitnessTuple(
        incarnation_id=previous.incarnation_id,
        epoch=previous.epoch,
        generation=previous.generation + 1,
        attempt_count=previous.attempt_count + 1,
        chain_head=head,
    )


def test_legacy_schema_without_payload_digest_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "legacy-witness.sqlite"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE witness_state (
                operation_id TEXT PRIMARY KEY,
                incarnation_id TEXT NOT NULL,
                epoch INTEGER NOT NULL,
                generation INTEGER NOT NULL,
                attempt_count INTEGER NOT NULL,
                chain_head TEXT NOT NULL,
                request_count INTEGER NOT NULL,
                last_request_id TEXT,
                last_request_digest TEXT
            );
            CREATE TABLE witness_requests (
                operation_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                sequence_no INTEGER NOT NULL,
                request_digest TEXT NOT NULL,
                previous_json TEXT NOT NULL,
                current_json TEXT NOT NULL,
                PRIMARY KEY(operation_id, request_id),
                UNIQUE(operation_id, sequence_no)
            );
            """
        )

    with pytest.raises(WitnessIntegrityError, match="witness_schema_incompatible"):
        SQLiteFakeWitness(path)


def test_request_result_survives_restart_and_delayed_retry(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        first = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a", epoch=3
        )
        result_1 = witness.advance(
            operation_id="op-1", expected=first, next_value=_next(first, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        result_2 = witness.advance(
            operation_id="op-1", expected=result_1.current,
            next_value=_next(result_1.current, head="b" * 64),
            request_id="request-2", payload_digest="payload-b",
        )
        assert result_2.current.generation == 2

    with SQLiteFakeWitness(path) as restarted:
        replay = restarted.advance(
            operation_id="op-1", expected=first, next_value=_next(first, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        assert replay.replayed
        assert replay.current == result_1.current
        assert restarted.read("op-1") == result_2.current


def test_request_id_equivocation_does_not_mutate_state(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(operation_id="op-1", incarnation_id="primary-a")
        committed = witness.advance(
            operation_id="op-1", expected=initial, next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        with pytest.raises(WitnessRequestEquivocation):
            witness.advance(
                operation_id="op-1", expected=initial, next_value=_next(initial, head="c" * 64),
                request_id="request-1", payload_digest="payload-c",
            )
        assert witness.read("op-1") == committed.current


def test_stale_distinct_successor_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(operation_id="op-1", incarnation_id="primary-a")
        winner = witness.advance(
            operation_id="op-1", expected=initial, next_value=_next(initial, head="a" * 64),
            request_id="winner", payload_digest="payload-a",
        )
        with pytest.raises(WitnessConflict, match="witness_expected_tuple_mismatch"):
            witness.advance(
                operation_id="op-1", expected=initial, next_value=_next(initial, head="b" * 64),
                request_id="loser", payload_digest="payload-b",
            )
        assert witness.read("op-1") == winner.current


def test_concurrent_competing_successors_commit_exactly_one(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(operation_id="op-1", incarnation_id="primary-a")

    def attempt(label: str):
        with SQLiteFakeWitness(path) as witness:
            return witness.advance(
                operation_id="op-1", expected=initial,
                next_value=_next(initial, head=label * 64),
                request_id=f"request-{label}", payload_digest=f"payload-{label}",
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt, label) for label in ("a", "b")]
        outcomes = []
        for future in futures:
            try:
                outcomes.append(future.result(timeout=10))
            except WitnessConflict:
                outcomes.append(None)
    assert sum(result is not None for result in outcomes) == 1
    with SQLiteFakeWitness(path) as witness:
        assert witness.read("op-1").attempt_count == 1


def test_request_result_rows_reject_ordinary_update_and_delete(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(operation_id="op-1", incarnation_id="primary-a")
        witness.advance(
            operation_id="op-1", expected=initial, next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        with pytest.raises(sqlite3.IntegrityError, match="witness_request_rows_immutable"):
            witness._connection.execute(
                "UPDATE witness_requests SET request_digest = ? "
                "WHERE operation_id = ? AND request_id = ?",
                ("tampered", "op-1", "request-1"),
            )
        with pytest.raises(sqlite3.IntegrityError, match="witness_request_rows_immutable"):
            witness._connection.execute(
                "DELETE FROM witness_requests WHERE operation_id = ? AND request_id = ?",
                ("op-1", "request-1"),
            )
        assert witness.read("op-1").attempt_count == 1


def test_missing_historical_request_row_fails_closed_on_reopen(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(operation_id="op-1", incarnation_id="primary-a")
        first = witness.advance(
            operation_id="op-1", expected=initial, next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        witness.advance(
            operation_id="op-1", expected=first.current,
            next_value=_next(first.current, head="b" * 64),
            request_id="request-2", payload_digest="payload-b",
        )
    with sqlite3.connect(path) as connection:
        # Simulate an administrator bypassing the fixture's ordinary-write
        # guard; SQLite triggers are not a security boundary against DDL access.
        connection.execute("DROP TRIGGER witness_requests_no_delete")
        connection.execute(
            "DELETE FROM witness_requests WHERE operation_id = ? AND request_id = ?",
            ("op-1", "request-1"),
        )
    with pytest.raises(WitnessIntegrityError, match="witness_request_count_mismatch"):
        SQLiteFakeWitness(path)


def test_rejected_transition_persists_neither_state_nor_request_row(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(operation_id="op-1", incarnation_id="primary-a")
        stale = _next(initial, head="x" * 64)
        with pytest.raises(WitnessConflict, match="witness_expected_tuple_mismatch"):
            witness.advance(
                operation_id="op-1", expected=stale,
                next_value=_next(stale, head="y" * 64),
                request_id="never-commit", payload_digest="payload",
            )
        assert witness.read("op-1") == initial
        count = witness._connection.execute(
            "SELECT COUNT(*) FROM witness_requests WHERE operation_id = ?",
            ("op-1",),
        ).fetchone()[0]
        assert count == 0


def test_historical_row_rewrite_with_preserved_count_fails_closed_on_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        first = witness.advance(
            operation_id="op-1", expected=initial,
            next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        witness.advance(
            operation_id="op-1", expected=first.current,
            next_value=_next(first.current, head="b" * 64),
            request_id="request-2", payload_digest="payload-b",
        )

    with sqlite3.connect(path) as connection:
        # Model an administrator with DDL access rewriting one historical
        # result while preserving row count, request digest, and final row.
        connection.execute("DROP TRIGGER witness_requests_no_update")
        tampered = SQLiteFakeWitness._tuple_json(
            WitnessTuple("primary-a", 0, 1, 1, "c" * 64)
        )
        connection.execute(
            "UPDATE witness_requests SET current_json = ? "
            "WHERE operation_id = ? AND request_id = ?",
            (tampered, "op-1", "request-1"),
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM witness_requests WHERE operation_id = ?",
            ("op-1",),
        ).fetchone()[0] == 2

    with pytest.raises(
        WitnessIntegrityError, match="witness_request_digest_mismatch"
    ):
        SQLiteFakeWitness(path)


def test_request_ledger_uses_explicit_sequence_not_rowid(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        first = witness.advance(
            operation_id="op-1", expected=initial,
            next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        witness.advance(
            operation_id="op-1", expected=first.current,
            next_value=_next(first.current, head="b" * 64),
            request_id="request-2", payload_digest="payload-b",
        )

    with sqlite3.connect(path) as connection:
        # Simulate privileged metadata corruption. Explicit sequence numbers
        # must be checked independently of SQLite's physical rowid ordering.
        connection.execute("DROP TRIGGER witness_requests_no_update")
        connection.execute(
            "UPDATE witness_requests SET sequence_no = 3 "
            "WHERE operation_id = ? AND request_id = ?",
            ("op-1", "request-1"),
        )

    with pytest.raises(
        WitnessIntegrityError, match="witness_request_sequence_discontinuity"
    ):
        SQLiteFakeWitness(path)


def test_historical_request_digest_tampering_fails_closed_on_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        first = witness.advance(
            operation_id="op-1", expected=initial,
            next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        witness.advance(
            operation_id="op-1", expected=first.current,
            next_value=_next(first.current, head="b" * 64),
            request_id="request-2", payload_digest="payload-b",
        )

    with sqlite3.connect(path) as connection:
        # Model privileged mutation while leaving the current state and final
        # request metadata intact. Reopen must recompute every historical digest.
        connection.execute("DROP TRIGGER witness_requests_no_update")
        connection.execute(
            "UPDATE witness_requests SET request_digest = ? "
            "WHERE operation_id = ? AND request_id = ?",
            ("0" * 64, "op-1", "request-1"),
        )

    with pytest.raises(
        WitnessIntegrityError, match="witness_request_digest_mismatch"
    ):
        SQLiteFakeWitness(path)


def test_orphan_request_rows_fail_closed_on_reopen(tmp_path: Path) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path):
        pass

    # Foreign-key enforcement is connection-local. Model a writer that opens
    # the same file with enforcement disabled and inserts an orphan row.
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            """
            INSERT INTO witness_requests
                (operation_id, request_id, sequence_no, request_digest,
                 payload_digest, previous_json, current_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            ("missing-operation", "orphan-request", 1, "digest", "payload", "{}", "{}"),
        )

    with pytest.raises(WitnessIntegrityError, match="witness_orphan_request_rows"):
        SQLiteFakeWitness(path)


def test_concurrent_same_request_id_returns_one_commit_and_one_replay(
    tmp_path: Path,
) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as setup:
        initial = setup.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )

    # Open both independent connections before racing; the transaction lock,
    # not connection initialization, is the synchronization under test.
    first = SQLiteFakeWitness(path)
    second = SQLiteFakeWitness(path)
    next_value = _next(initial, head="a" * 64)

    def advance(witness: SQLiteFakeWitness):
        return witness.advance(
            operation_id="op-1", expected=initial, next_value=next_value,
            request_id="stable-request", payload_digest="same-payload",
        )

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [
                future.result(timeout=10)
                for future in (
                    pool.submit(advance, first),
                    pool.submit(advance, second),
                )
            ]
        assert sorted(result.replayed for result in results) == [False, True]
        assert results[0].current == results[1].current == next_value
        assert results[0].request_digest == results[1].request_digest
    finally:
        first.close()
        second.close()

    with SQLiteFakeWitness(path) as reopened:
        assert reopened.read("op-1") == next_value
        count = reopened._connection.execute(
            "SELECT COUNT(*) FROM witness_requests WHERE operation_id = ?",
            ("op-1",),
        ).fetchone()[0]
        assert count == 1


@pytest.mark.parametrize(
    "column,value",
    [("request_id", sqlite3.Binary(b"binary-request")),
     ("request_digest", sqlite3.Binary(b"binary-digest")),
     ("payload_digest", sqlite3.Binary(b"binary-payload"))],
)
def test_non_text_request_ledger_identity_fails_closed_on_reopen(
    tmp_path: Path, column: str, value: object,
) -> None:
    path = tmp_path / "non-text-request-identity.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        witness.advance(
            operation_id="op-1", expected=initial,
            next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )

    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER witness_requests_no_update")
        connection.execute(
            f"UPDATE witness_requests SET {column} = ? "
            "WHERE operation_id = ? AND request_id = ?",
            (value, "op-1", "request-1"),
        )

    with pytest.raises(
        WitnessIntegrityError, match="witness_request_identity_invalid"
    ):
        SQLiteFakeWitness(path)


@pytest.mark.parametrize(
    "invalid_expected,invalid_next",
    [
        (
            WitnessTuple("primary-a", 0, False, 0, ""),
            WitnessTuple("primary-a", 0, 1, 1, "a" * 64),
        ),
        (
            WitnessTuple("primary-a", 0, 0, 0, ""),
            WitnessTuple("primary-a", 0, True, 1, "a" * 64),
        ),
        (
            WitnessTuple("primary-a", -1, 0, 0, ""),
            WitnessTuple("primary-a", -1, 1, 1, "a" * 64),
        ),
    ],
)
def test_invalid_tuple_numeric_types_fail_before_transaction(
    tmp_path: Path,
    invalid_expected: WitnessTuple,
    invalid_next: WitnessTuple,
) -> None:
    path = tmp_path / "witness.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        with pytest.raises(ValueError, match="witness_tuple_invalid"):
            witness.advance(
                operation_id="op-1",
                expected=invalid_expected,
                next_value=invalid_next,
                request_id="invalid-tuple",
                payload_digest="payload",
            )
        assert witness.read("op-1") == initial
        count = witness._connection.execute(
            "SELECT COUNT(*) FROM witness_requests WHERE operation_id = ?",
            ("op-1",),
        ).fetchone()[0]
        assert count == 0


@pytest.mark.parametrize(
    "missing_column",
    ["incarnation_id", "request_count", "last_request_digest"],
)
def test_incomplete_state_schema_fails_closed_on_reopen(
    tmp_path: Path, missing_column: str,
) -> None:
    path = tmp_path / "incomplete-state-schema.sqlite"
    definitions = {
        "operation_id": "TEXT PRIMARY KEY",
        "incarnation_id": "TEXT NOT NULL",
        "epoch": "INTEGER NOT NULL",
        "generation": "INTEGER NOT NULL",
        "attempt_count": "INTEGER NOT NULL",
        "chain_head": "TEXT NOT NULL",
        "request_count": "INTEGER NOT NULL",
        "last_request_id": "TEXT",
        "last_request_digest": "TEXT",
    }
    columns = ", ".join(
        f"{name} {definition}"
        for name, definition in definitions.items()
        if name != missing_column
    )
    with sqlite3.connect(path) as connection:
        connection.execute(f"CREATE TABLE witness_state ({columns})")

    with pytest.raises(
        WitnessIntegrityError, match="witness_schema_incompatible"
    ):
        SQLiteFakeWitness(path)


@pytest.mark.parametrize(
    "schema_variant",
    ["state_without_primary_key", "requests_without_primary_key",
     "requests_without_sequence_unique_key"],
)
def test_missing_witness_uniqueness_constraints_fail_closed(
    tmp_path: Path, schema_variant: str,
) -> None:
    path = tmp_path / f"{schema_variant}.sqlite"
    state_key = "" if schema_variant == "state_without_primary_key" else (
        ", PRIMARY KEY(operation_id)"
    )
    request_key = (
        ", PRIMARY KEY(operation_id, request_id), "
        "UNIQUE(operation_id, sequence_no)"
    )
    if schema_variant == "requests_without_primary_key":
        request_key = ""
    elif schema_variant == "requests_without_sequence_unique_key":
        request_key = ", PRIMARY KEY(operation_id, request_id)"

    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE witness_state ("
            "operation_id TEXT NOT NULL, incarnation_id TEXT NOT NULL, "
            "epoch INTEGER NOT NULL, generation INTEGER NOT NULL, "
            "attempt_count INTEGER NOT NULL, chain_head TEXT NOT NULL, "
            "request_count INTEGER NOT NULL, last_request_id TEXT, "
            f"last_request_digest TEXT{state_key})"
        )
        connection.execute(
            "CREATE TABLE witness_requests ("
            "operation_id TEXT NOT NULL, request_id TEXT NOT NULL, "
            "sequence_no INTEGER NOT NULL, request_digest TEXT NOT NULL, "
            "payload_digest TEXT NOT NULL, previous_json TEXT NOT NULL, "
            f"current_json TEXT NOT NULL{request_key})"
        )

    with pytest.raises(
        WitnessIntegrityError, match="witness_schema_incompatible"
    ):
        SQLiteFakeWitness(path)


@pytest.mark.parametrize(
    "column,value,error",
    [
        ("incarnation_id", "", "witness_state_tuple_invalid"),
        ("operation_id", "", "witness_state_identity_invalid"),
    ],
)
def test_empty_witness_state_identity_fails_closed_on_reopen(
    tmp_path: Path, column: str, value: str, error: str,
) -> None:
    path = tmp_path / "empty-witness-state.sqlite"
    with SQLiteFakeWitness(path) as witness:
        witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )

    # The test parameter is a closed set of schema-owned column names.
    with sqlite3.connect(path) as connection:
        connection.execute(
            f"UPDATE witness_state SET {column} = ?",
            (value,),
        )

    with pytest.raises(WitnessIntegrityError, match=error):
        SQLiteFakeWitness(path)


@pytest.mark.parametrize("field", ["operation_id", "incarnation_id"])
def test_create_operation_rejects_non_text_identity_before_write(
    tmp_path: Path, field: str,
) -> None:
    path = tmp_path / "invalid-create-identity.sqlite"
    values = {"operation_id": "op-1", "incarnation_id": "primary-a"}
    values[field] = b"binary-identity"
    with SQLiteFakeWitness(path) as witness:
        with pytest.raises(ValueError, match="invalid_witness_operation_identity"):
            witness.create_operation(**values)
        count = witness._connection.execute(
            "SELECT COUNT(*) FROM witness_state"
        ).fetchone()[0]
        assert count == 0

    with SQLiteFakeWitness(path) as reopened:
        assert reopened._connection.execute(
            "SELECT COUNT(*) FROM witness_state"
        ).fetchone()[0] == 0


@pytest.mark.parametrize("field", ["operation_id", "request_id", "payload_digest"])
def test_advance_rejects_non_text_identity_before_write(
    tmp_path: Path, field: str,
) -> None:
    path = tmp_path / "invalid-advance-identity.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        values = {
            "operation_id": "op-1",
            "expected": initial,
            "next_value": _next(initial, head="a" * 64),
            "request_id": "request-1",
            "payload_digest": "payload-a",
        }
        values[field] = b"binary-identity"
        with pytest.raises(ValueError, match="witness_request_identity_required"):
            witness.advance(**values)
        assert witness.read("op-1") == initial
        count = witness._connection.execute(
            "SELECT COUNT(*) FROM witness_requests WHERE operation_id = ?",
            ("op-1",),
        ).fetchone()[0]
        assert count == 0

    with SQLiteFakeWitness(path) as reopened:
        assert reopened.read("op-1") == initial
        assert reopened._connection.execute(
            "SELECT COUNT(*) FROM witness_requests WHERE operation_id = ?",
            ("op-1",),
        ).fetchone()[0] == 0


def test_malformed_replay_record_fails_closed_and_rolls_back_transaction(
    tmp_path: Path,
) -> None:
    path = tmp_path / "malformed-live-replay.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        next_value = _next(initial, head="a" * 64)
        witness.advance(
            operation_id="op-1", expected=initial, next_value=next_value,
            request_id="stable-request", payload_digest="payload-a",
        )

        # Simulate an out-of-band privileged writer changing a retained result
        # after startup validation but before a delayed idempotent retry.
        with sqlite3.connect(path) as external:
            external.execute("DROP TRIGGER witness_requests_no_update")
            external.execute(
                "UPDATE witness_requests SET current_json = ? "
                "WHERE operation_id = ? AND request_id = ?",
                ("{malformed-json", "op-1", "stable-request"),
            )

        with pytest.raises(
            WitnessIntegrityError, match="witness_request_tuple_malformed"
        ):
            witness.advance(
                operation_id="op-1", expected=initial, next_value=next_value,
                request_id="stable-request", payload_digest="payload-a",
            )

        assert not witness._connection.in_transaction
        with pytest.raises(
            WitnessIntegrityError, match="witness_request_tuple_malformed"
        ):
            witness.read("op-1")


def test_live_read_rejects_corrupted_state_tuple_as_integrity_error(
    tmp_path: Path,
) -> None:
    path = tmp_path / "live-corrupt-state.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        assert witness.read("op-1") == initial

        # Model an out-of-band writer changing durable state after startup.
        with sqlite3.connect(path) as external:
            external.execute("PRAGMA ignore_check_constraints = ON")
            external.execute(
                "UPDATE witness_state SET epoch = -1 WHERE operation_id = ?",
                ("op-1",),
            )

        with pytest.raises(
            WitnessIntegrityError, match="witness_state_tuple_invalid"
        ):
            witness.read("op-1")



def test_delayed_replay_revalidates_historical_chain_after_open(tmp_path: Path) -> None:
    path = tmp_path / "live-historical-tamper.sqlite"
    witness = SQLiteFakeWitness(path)
    try:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        first = witness.advance(
            operation_id="op-1", expected=initial,
            next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        second = witness.advance(
            operation_id="op-1", expected=first.current,
            next_value=_next(first.current, head="b" * 64),
            request_id="request-2", payload_digest="payload-b",
        )

        # The witness instance has already validated the chain. Simulate a
        # privileged writer rewriting a non-final row without changing count
        # or the final result, then attempt a delayed replay on the open handle.
        with sqlite3.connect(path) as external:
            external.execute("DROP TRIGGER witness_requests_no_update")
            tampered = SQLiteFakeWitness._tuple_json(
                WitnessTuple("primary-a", 0, 1, 1, "c" * 64)
            )
            external.execute(
                "UPDATE witness_requests SET current_json = ? "
                "WHERE operation_id = ? AND request_id = ?",
                (tampered, "op-1", "request-1"),
            )

        with pytest.raises(
            WitnessIntegrityError, match="witness_request_digest_mismatch"
        ):
            witness.advance(
                operation_id="op-1", expected=first.current,
                next_value=second.current, request_id="request-2",
                payload_digest="payload-b",
            )
        assert not witness._connection.in_transaction
    finally:
        witness.close()


def test_live_read_revalidates_historical_request_chain_after_open(
    tmp_path: Path,
) -> None:
    path = tmp_path / "live-read-historical-tamper.sqlite"
    witness = SQLiteFakeWitness(path)
    try:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        first = witness.advance(
            operation_id="op-1", expected=initial,
            next_value=_next(initial, head="a" * 64),
            request_id="request-1", payload_digest="payload-a",
        )
        witness.advance(
            operation_id="op-1", expected=first.current,
            next_value=_next(first.current, head="b" * 64),
            request_id="request-2", payload_digest="payload-b",
        )

        # Mutate an earlier retained row after this instance's startup check.
        with sqlite3.connect(path) as external:
            external.execute("DROP TRIGGER witness_requests_no_update")
            tampered = SQLiteFakeWitness._tuple_json(
                WitnessTuple("primary-a", 0, 1, 1, "c" * 64)
            )
            external.execute(
                "UPDATE witness_requests SET current_json = ? "
                "WHERE operation_id = ? AND request_id = ?",
                (tampered, "op-1", "request-1"),
            )

        with pytest.raises(
            WitnessIntegrityError, match="witness_request_digest_mismatch"
        ):
            witness.read("op-1")
        assert not witness._connection.in_transaction
    finally:
        witness.close()


def test_read_uses_one_snapshot_for_ledger_verification_and_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "read-snapshot.sqlite"
    with SQLiteFakeWitness(path) as reader, SQLiteFakeWitness(path) as writer:
        initial = reader.create_operation(
            operation_id="op-snapshot", incarnation_id="primary-a"
        )
        successor = _next(initial, head="d" * 64)
        verify = reader._verify_all_ledgers

        def verify_then_commit_concurrent_successor() -> None:
            verify()
            writer.advance(
                operation_id="op-snapshot",
                expected=initial,
                next_value=successor,
                request_id="concurrent-successor",
                payload_digest="payload-d",
            )

        # The writer commits after the reader has verified its initial ledger
        # but before the reader selects witness_state. A single read snapshot
        # must return the matching old tuple, never the unverified new tuple.
        monkeypatch.setattr(
            reader, "_verify_all_ledgers", verify_then_commit_concurrent_successor
        )
        assert reader.read("op-snapshot") == initial
        monkeypatch.setattr(reader, "_verify_all_ledgers", verify)
        assert reader.read("op-snapshot") == successor


def test_empty_ledger_rejects_empty_incarnation_after_open_and_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empty-ledger-invalid-incarnation.sqlite"
    witness = SQLiteFakeWitness(path)
    try:
        initial = witness.create_operation(
            operation_id="op-empty", incarnation_id="primary-a"
        )
        assert initial == WitnessTuple("primary-a", 0, 0, 0, "")
        with sqlite3.connect(path) as external:
            external.execute(
                "UPDATE witness_state SET incarnation_id = ? WHERE operation_id = ?",
                ("", "op-empty"),
            )

        with pytest.raises(
            WitnessIntegrityError, match="witness_state_tuple_invalid"
        ):
            witness.read("op-empty")
    finally:
        witness.close()

    with pytest.raises(
        WitnessIntegrityError, match="witness_state_tuple_invalid"
    ):
        SQLiteFakeWitness(path)


def test_renamed_retained_request_id_fails_closed_on_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "renamed-request.sqlite"
    with SQLiteFakeWitness(path) as witness:
        initial = witness.create_operation(
            operation_id="op-1", incarnation_id="primary-a"
        )
        witness.advance(
            operation_id="op-1", expected=initial,
            next_value=_next(initial, head="a" * 64),
            request_id="original-request", payload_digest="payload-a",
        )

    with sqlite3.connect(path) as connection:
        # Simulate a privileged rewrite of the stable replay identity while
        # preserving the row count, sequence, tuple chain, and final state.
        connection.execute("DROP TRIGGER witness_requests_no_update")
        connection.execute(
            "UPDATE witness_requests SET request_id = ? "
            "WHERE operation_id = ? AND request_id = ?",
            ("renamed-request", "op-1", "original-request"),
        )
        connection.execute(
            "UPDATE witness_state SET last_request_id = ? WHERE operation_id = ?",
            ("renamed-request", "op-1"),
        )

    with pytest.raises(
        WitnessIntegrityError, match="witness_request_digest_mismatch"
    ):
        SQLiteFakeWitness(path)
