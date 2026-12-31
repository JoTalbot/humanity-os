"""Restart and concurrency tests for the durable fake receiver fixture."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from research_prototypes.outbox_fake_receiver import (
    ReceiverConflict,
    ReceiverIntegrityError,
    SQLiteFakeReceiver,
)



def test_failed_receiver_insert_rolls_back_and_allows_safe_retry(
    tmp_path: Path,
) -> None:
    database = tmp_path / "receiver-write-failure.sqlite"
    request = {"amount": 17, "currency": "USD"}

    with SQLiteFakeReceiver(database) as receiver:
        receiver._connection.execute(
            """
            CREATE TRIGGER reject_receiver_effect
            BEFORE INSERT ON receiver_effects
            BEGIN
                SELECT RAISE(ABORT, 'injected_receiver_write_failure');
            END
            """
        )

        with pytest.raises(
            sqlite3.IntegrityError, match="injected_receiver_write_failure"
        ):
            receiver.apply(
                scope="payments:create",
                idempotency_key="retry-after-abort",
                request=request,
            )

        assert not receiver._connection.in_transaction
        assert receiver.effect_count() == 0

        receiver._connection.execute("DROP TRIGGER reject_receiver_effect")
        retry = receiver.apply(
            scope="payments:create",
            idempotency_key="retry-after-abort",
            request=request,
        )

        assert not retry.replayed
        assert receiver.effect_count() == 1



def test_lost_ack_restart_and_same_key_retry_produce_one_effect(
    tmp_path: Path,
) -> None:
    database = tmp_path / "receiver.sqlite"
    request = {"amount": 17, "currency": "USD", "recipient": "acct-7"}

    with SQLiteFakeReceiver(database) as receiver:
        first = receiver.apply(
            scope="payments:create", idempotency_key="operation-v1", request=request
        )
        assert not first.replayed
        # Model process death after the receiver commits but before the caller
        # receives/records the response: the receiver object is discarded.
        assert receiver.effect_count() == 1

    with SQLiteFakeReceiver(database) as restarted:
        retry = restarted.apply(
            scope="payments:create", idempotency_key="operation-v1", request=request
        )
        assert retry.replayed
        assert retry.effect_id == first.effect_id
        assert restarted.effect_count() == 1



def test_same_key_with_changed_request_is_rejected_after_restart(
    tmp_path: Path,
) -> None:
    database = tmp_path / "receiver-conflict.sqlite"
    with SQLiteFakeReceiver(database) as receiver:
        receiver.apply(
            scope="payments:create",
            idempotency_key="operation-v1",
            request={"amount": 17, "currency": "USD"},
        )

    with SQLiteFakeReceiver(database) as restarted:
        with pytest.raises(ReceiverConflict, match="idempotency_key_payload_mismatch"):
            restarted.apply(
                scope="payments:create",
                idempotency_key="operation-v1",
                request={"amount": 18, "currency": "USD"},
            )
        assert restarted.effect_count() == 1



@pytest.mark.parametrize(
    ("column", "corrupt_value"),
    [
        ("result_json", '{"amount":999,"currency":"USD"}'),
        ("effect_id", "tampered-effect-id"),
    ],
)
def test_same_key_retry_rejects_corrupted_persisted_result(
    tmp_path: Path, column: str, corrupt_value: str
) -> None:
    database = tmp_path / f"receiver-corruption-{column}.sqlite"
    request = {"amount": 17, "currency": "USD"}

    with SQLiteFakeReceiver(database) as receiver:
        receiver.apply(
            scope="payments:create",
            idempotency_key="integrity-key",
            request=request,
        )
        # The column name is selected from a closed test parameter set.
        receiver._connection.execute(
            f"UPDATE receiver_effects SET {column} = ? "
            "WHERE scope = ? AND idempotency_key = ?",
            (corrupt_value, "payments:create", "integrity-key"),
        )

        with pytest.raises(
            ReceiverIntegrityError, match="persisted_receiver_result_corrupt"
        ):
            receiver.apply(
                scope="payments:create",
                idempotency_key="integrity-key",
                request=request,
            )

        assert not receiver._connection.in_transaction
        assert receiver.effect_count() == 1


def test_same_key_in_different_scopes_isolated(tmp_path: Path) -> None:
    with SQLiteFakeReceiver(tmp_path / "scopes.sqlite") as receiver:
        first = receiver.apply(
            scope="payments:create", idempotency_key="same-key", request={"n": 1}
        )
        second = receiver.apply(
            scope="refunds:create", idempotency_key="same-key", request={"n": 1}
        )
        assert first.effect_id != second.effect_id
        assert receiver.effect_count() == 2


def test_effect_id_encoding_is_unambiguous_for_backslash_zero_sequences(
    tmp_path: Path,
) -> None:
    # The old delimiter concatenation mapped both tuples to the same byte
    # sequence even though the stored SQLite identities were distinct.
    with SQLiteFakeReceiver(tmp_path / "effect-id-encoding.sqlite") as receiver:
        first = receiver.apply(
            scope=r"a\0b", idempotency_key="c", request={"n": 1}
        )
        second = receiver.apply(
            scope="a", idempotency_key=r"b\0c", request={"n": 1}
        )

    assert first.effect_id != second.effect_id



def test_concurrent_duplicate_requests_commit_one_effect(tmp_path: Path) -> None:
    database = tmp_path / "receiver-race.sqlite"
    request = {"amount": 17, "currency": "USD"}

    def send() -> str:
        with SQLiteFakeReceiver(database) as receiver:
            return receiver.apply(
                scope="payments:create", idempotency_key="operation-v1",
                request=request,
            ).effect_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: send(), range(8)))

    assert len(set(results)) == 1
    with SQLiteFakeReceiver(database) as receiver:
        assert receiver.effect_count() == 1


@pytest.mark.parametrize(
    "request_value",
    [
        {1: "numeric key"},
        {"nested": {False: "boolean key"}},
        {"amount": float("nan")},
        {"amount": float("inf")},
        {"unsupported": object()},
    ],
)


def test_noncanonical_json_requests_are_rejected_before_write(
    tmp_path: Path, request_value: dict[object, object]
) -> None:
    with SQLiteFakeReceiver(tmp_path / "invalid.sqlite") as receiver:
        with pytest.raises((TypeError, ValueError)):
            receiver.apply(
                scope="payments:create",
                idempotency_key="invalid-request",
                request=request_value,  # type: ignore[arg-type]
            )
        assert receiver.effect_count() == 0



@pytest.mark.parametrize("container_kind", ["list", "dict"])


def test_circular_json_containers_are_rejected_before_write(
    tmp_path: Path, container_kind: str
) -> None:
    circular_list: list[object] = []
    circular_list.append(circular_list)
    circular_dict: dict[str, object] = {}
    circular_dict["self"] = circular_dict
    request = {
        "nested": circular_list if container_kind == "list" else circular_dict
    }

    with SQLiteFakeReceiver(tmp_path / f"circular-{container_kind}.sqlite") as receiver:
        with pytest.raises(
            TypeError, match="request_must_not_contain_circular_references"
        ):
            receiver.apply(
                scope="payments:create",
                idempotency_key="circular-request",
                request=request,
            )
        assert receiver.effect_count() == 0



def test_receiver_reports_wal_full_profile(tmp_path: Path) -> None:
    with SQLiteFakeReceiver(tmp_path / "profile.sqlite") as receiver:
        assert receiver._connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert receiver._connection.execute("PRAGMA synchronous").fetchone()[0] == 2


@pytest.mark.parametrize(
    ("scope", "idempotency_key"),
    [
        ("", "key"),
        ("scope", ""),
        ("   ", "key"),
        ("scope", "   "),
        (7, "key"),
        (True, "key"),
        (b"scope", "key"),
        ("scope", 7),
        ("scope", False),
        ("scope", b"key"),
        ("scope", None),
        ("scøpe", "key"),
        ("scope\0suffix", "key"),
    ],
)


def test_identity_must_be_non_empty_ascii_text_before_write(
    tmp_path: Path, scope: object, idempotency_key: object
) -> None:
    with SQLiteFakeReceiver(tmp_path / "invalid-identity.sqlite") as receiver:
        with pytest.raises(ValueError, match="must_be_non_empty_ascii"):
            receiver.apply(
                scope=scope,  # type: ignore[arg-type]
                idempotency_key=idempotency_key,  # type: ignore[arg-type]
                request={"amount": 1},
            )
        assert receiver.effect_count() == 0



def test_process_exit_after_receiver_commit_replays_original_effect(
    tmp_path: Path,
) -> None:
    import subprocess
    import sys

    database = tmp_path / "receiver-process-exit.sqlite"
    script = """
import os
import sys
from research_prototypes.outbox_fake_receiver import SQLiteFakeReceiver

with SQLiteFakeReceiver(sys.argv[1]) as receiver:
    receiver.apply(
        scope="payments:create",
        idempotency_key="process-kill-key",
        request={"amount": 17, "currency": "USD"},
    )
    # Exit before __exit__ can close the still-open SQLite connection. This
    # models abrupt receiver death after commit but before ACK observation.
    os._exit(79)
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(database)],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
    )
    assert completed.returncode == 79

    with SQLiteFakeReceiver(database) as restarted:
        replay = restarted.apply(
            scope="payments:create",
            idempotency_key="process-kill-key",
            request={"currency": "USD", "amount": 17},
        )
        assert replay.replayed
        assert restarted.effect_count() == 1



def test_independent_processes_converge_on_one_receiver_effect(
    tmp_path: Path,
) -> None:
    import subprocess
    import sys

    database = tmp_path / "receiver-process-race.sqlite"
    script = """
import sys
from research_prototypes.outbox_fake_receiver import SQLiteFakeReceiver

with SQLiteFakeReceiver(sys.argv[1]) as receiver:
    result = receiver.apply(
        scope="payments:create",
        idempotency_key="shared-process-key",
        request={"amount": 17, "currency": "USD"},
    )
print(result.effect_id)
"""
    command = [sys.executable, "-c", script, str(database)]

    with ThreadPoolExecutor(max_workers=8) as pool:
        completed = list(
            pool.map(
                lambda _: subprocess.run(
                    command,
                    cwd=Path(__file__).resolve().parents[1],
                    capture_output=True,
                    text=True,
                    check=True,
                ),
                range(8),
            )
        )

    effect_ids = {result.stdout.strip() for result in completed}
    assert len(effect_ids) == 1
    with SQLiteFakeReceiver(database) as receiver:
        assert receiver.effect_count() == 1



def test_wal_backup_during_concurrent_receiver_writes_is_restorable(
    tmp_path: Path,
) -> None:
    """A live WAL backup must restore a self-consistent receiver snapshot."""
    import threading
    import time

    source = tmp_path / "receiver-live.sqlite"
    snapshot = tmp_path / "receiver-backup.sqlite"
    writer_started = threading.Event()
    writer_errors: list[BaseException] = []
    total = 80

    def write_batch() -> None:
        try:
            with SQLiteFakeReceiver(source) as receiver:
                for index in range(total):
                    receiver.apply(
                        scope="payments:create",
                        idempotency_key=f"backup-key-{index}",
                        request={
                            "amount": index,
                            "note": "x" * 256,
                            "currency": "USD",
                        },
                    )
                    if index == 0:
                        writer_started.set()
                    time.sleep(0.001)
        except (sqlite3.Error, OSError) as exc:
            writer_errors.append(exc)
            writer_started.set()

    writer = threading.Thread(target=write_batch)
    writer.start()
    assert writer_started.wait(timeout=5)

    source_connection = sqlite3.connect(source, timeout=10)
    target_connection = sqlite3.connect(snapshot, timeout=10)
    try:
        source_connection.backup(
            target_connection,
            pages=1,
            sleep=0.001,
        )
    finally:
        target_connection.close()
        source_connection.close()
    writer.join(timeout=10)

    assert not writer.is_alive(), "receiver writer did not finish"
    assert not writer_errors, repr(writer_errors)

    with SQLiteFakeReceiver(snapshot) as restored:
        rows = restored._connection.execute(
            """
            SELECT scope, idempotency_key, request_digest, effect_id, result_json
            FROM receiver_effects
            ORDER BY idempotency_key
            """
        ).fetchall()
        assert 1 <= len(rows) <= total
        for scope, key, digest, effect_id, result_json in rows:
            assert scope == "payments:create"
            assert key.startswith("backup-key-")
            assert hashlib.sha256(result_json.encode("ascii")).hexdigest() == digest
            identity_bytes = json.dumps(
                [scope, key, digest], ensure_ascii=True, separators=(",", ":")
            ).encode("ascii")
            assert effect_id == hashlib.sha256(identity_bytes).hexdigest()
        assert restored.effect_count() == len(rows)

    with SQLiteFakeReceiver(source) as live:
        assert live.effect_count() == total



def test_expired_receiver_deduplication_retention_allows_duplicate_effect(
    tmp_path: Path,
) -> None:
    """Model provider key expiry with a separate, non-expiring effect ledger."""
    database = tmp_path / "receiver-retention-expiry.sqlite"
    request = {"amount": 17, "currency": "USD"}
    identity = {"scope": "payments:create", "idempotency_key": "retention-key"}

    with SQLiteFakeReceiver(database) as receiver:
        receiver._connection.execute(
            """
            CREATE TABLE business_effects (
                effect_sequence INTEGER PRIMARY KEY,
                scope TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                request_json TEXT NOT NULL
            )
            """
        )

        original = receiver.apply(**identity, request=request)
        assert not original.replayed
        receiver._connection.execute(
            """
            INSERT INTO business_effects (scope, idempotency_key, request_json)
            VALUES (?, ?, ?)
            """,
            (
                identity["scope"],
                identity["idempotency_key"],
                '{"amount":17,"currency":"USD"}',
            ),
        )
        assert receiver._connection.execute(
            "SELECT COUNT(*) FROM business_effects"
        ).fetchone()[0] == 1

        # The fixture has no TTL policy. Removing only the dedupe row models
        # expiry while the independently retained business effect survives.
        receiver._connection.execute(
            """
            DELETE FROM receiver_effects
            WHERE scope = ? AND idempotency_key = ?
            """,
            (identity["scope"], identity["idempotency_key"]),
        )

        replay_after_expiry = receiver.apply(**identity, request=request)
        assert not replay_after_expiry.replayed
        receiver._connection.execute(
            """
            INSERT INTO business_effects (scope, idempotency_key, request_json)
            VALUES (?, ?, ?)
            """,
            (
                identity["scope"],
                identity["idempotency_key"],
                '{"amount":17,"currency":"USD"}',
            ),
        )
        assert receiver._connection.execute(
            "SELECT COUNT(*) FROM business_effects"
        ).fetchone()[0] == 2


def test_concurrent_same_key_with_different_requests_fails_closed(
    tmp_path: Path,
) -> None:
    """Only one competing payload may win a receiver idempotency identity."""
    database = tmp_path / "receiver-conflicting-race.sqlite"
    attempts = 8

    def send(amount: int) -> tuple[str, str | None]:
        try:
            with SQLiteFakeReceiver(database) as receiver:
                result = receiver.apply(
                    scope="payments:create",
                    idempotency_key="one-shared-key",
                    request={"amount": amount, "currency": "USD"},
                )
                return ("accepted", result.effect_id)
        except ReceiverConflict:
            return ("conflict", None)

    with ThreadPoolExecutor(max_workers=attempts) as pool:
        outcomes = list(pool.map(send, range(attempts)))

    accepted = [effect_id for state, effect_id in outcomes if state == "accepted"]
    conflicts = [state for state, _ in outcomes if state == "conflict"]
    assert len(accepted) == 1
    assert len(conflicts) == attempts - 1


def test_process_exit_before_receiver_commit_discards_uncommitted_effect(
    tmp_path: Path,
) -> None:
    """An abrupt exit with an open write transaction must not publish an effect."""
    import subprocess
    import sys

    database = tmp_path / "receiver-before-commit-exit.sqlite"
    script = """
import os
import sys
from research_prototypes.outbox_fake_receiver import SQLiteFakeReceiver

with SQLiteFakeReceiver(sys.argv[1]) as receiver:
    receiver._connection.execute("BEGIN IMMEDIATE")
    receiver._connection.execute(
        "INSERT INTO receiver_effects "
        "(scope, idempotency_key, request_digest, effect_id, result_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            "payments:create",
            "pre-commit-crash-key",
            "uncommitted-digest",
            "uncommitted-effect",
            '{"amount":17}',
        ),
    )
    # Simulate process death after the row write but before COMMIT/ACK.
    os._exit(80)
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(database)],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
    )
    assert completed.returncode == 80

    with SQLiteFakeReceiver(database) as restarted:
        assert restarted.effect_count() == 0
        retry = restarted.apply(
            scope="payments:create",
            idempotency_key="pre-commit-crash-key",
            request={"amount": 17},
        )
        assert not retry.replayed
        assert restarted.effect_count() == 1

    with SQLiteFakeReceiver(database) as verified:
        replay = verified.apply(
            scope="payments:create",
            idempotency_key="pre-commit-crash-key",
            request={"amount": 17},
        )
        assert replay.replayed
        assert replay.effect_id == retry.effect_id
        assert verified.effect_count() == 1
