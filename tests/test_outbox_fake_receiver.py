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
    "request",
    [
        {1: "numeric key"},
        {"nested": {False: "boolean key"}},
        {"amount": float("nan")},
        {"amount": float("inf")},
        {"unsupported": object()},
    ],
)
def test_noncanonical_json_requests_are_rejected_before_write(
    tmp_path: Path, request: dict[object, object]
) -> None:
    with SQLiteFakeReceiver(tmp_path / "invalid.sqlite") as receiver:
        with pytest.raises((TypeError, ValueError)):
            receiver.apply(
                scope="payments:create",
                idempotency_key="invalid-request",
                request=request,  # type: ignore[arg-type]
            )
        assert receiver.effect_count() == 0


def test_receiver_reports_wal_full_profile(tmp_path: Path) -> None:
    with SQLiteFakeReceiver(tmp_path / "profile.sqlite") as receiver:
        assert receiver._connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert receiver._connection.execute("PRAGMA synchronous").fetchone()[0] == 2
