"""Restart and concurrency tests for the durable fake receiver fixture."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from research_prototypes.outbox_fake_receiver import (
    ReceiverConflict,
    SQLiteFakeReceiver,
)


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
# Simulate abrupt receiver process death after durable commit and before
# the caller can observe or persist the acknowledgement.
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
