#!/usr/bin/env python3
"""Probe Outbox lease expiry versus same-attempt late outcome reconciliation.

This is a disposable SQLite state-machine experiment, not the production store.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import multiprocessing
import sqlite3
import tempfile
import uuid
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE operations (
    operation_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    current_attempt_id TEXT,
    updated_at INTEGER NOT NULL
);
CREATE TABLE attempts (
    attempt_id TEXT PRIMARY KEY,
    operation_id TEXT NOT NULL REFERENCES operations(operation_id),
    claim_token TEXT NOT NULL,
    worker_id TEXT NOT NULL,
    lease_until INTEGER NOT NULL,
    state TEXT NOT NULL
);
CREATE TABLE events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id TEXT NOT NULL,
    attempt_id TEXT,
    kind TEXT NOT NULL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize(path: str | Path) -> None:
    with closing(connect(path)) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT INTO operations VALUES (?, 'pending', NULL, 0)",
            ("op-1",),
        )


def claim(
    path: str | Path, worker_id: str, lease_until: int
) -> tuple[str, str] | None:
    attempt_id = str(uuid.uuid4())
    token = str(uuid.uuid4())
    with closing(connect(path)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT state FROM operations WHERE operation_id = 'op-1'"
        ).fetchone()
        if row is None or row[0] != "pending":
            connection.rollback()
            return None
        connection.execute(
            """INSERT INTO attempts
               VALUES (?, 'op-1', ?, ?, ?, 'claimed')""",
            (attempt_id, token, worker_id, lease_until),
        )
        changed = connection.execute(
            """UPDATE operations
               SET state = 'claimed', current_attempt_id = ?, updated_at = 1
               WHERE operation_id = 'op-1' AND state = 'pending'""",
            (attempt_id,),
        ).rowcount
        if changed != 1:
            connection.rollback()
            return None
        connection.execute(
            "INSERT INTO events(operation_id, attempt_id, kind) VALUES (?, ?, ?)",
            ("op-1", attempt_id, "claimed"),
        )
        connection.commit()
    return attempt_id, token


def expire_claim(path: str, attempt_id: str, now: int) -> bool:
    with closing(connect(path)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT state, current_attempt_id FROM operations
               WHERE operation_id = 'op-1'"""
        ).fetchone()
        if row != ("claimed", attempt_id):
            connection.rollback()
            return False
        lease = connection.execute(
            "SELECT lease_until FROM attempts WHERE attempt_id = ?",
            (attempt_id,),
        ).fetchone()
        if lease is None or lease[0] > now:
            connection.rollback()
            return False
        connection.execute(
            "UPDATE operations SET state = 'unknown', updated_at = ? "
            "WHERE operation_id = 'op-1' AND current_attempt_id = ?",
            (now, attempt_id),
        )
        connection.execute(
            "UPDATE attempts SET state = 'unknown' WHERE attempt_id = ?",
            (attempt_id,),
        )
        connection.execute(
            "INSERT INTO events(operation_id, attempt_id, kind) VALUES (?, ?, ?)",
            ("op-1", attempt_id, "lease_expired_unknown"),
        )
        connection.commit()
        return True


def record_delivered(path: str, attempt_id: str, token: str) -> bool:
    with closing(connect(path)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT state, current_attempt_id FROM operations
               WHERE operation_id = 'op-1'"""
        ).fetchone()
        attempt = connection.execute(
            """SELECT claim_token, state FROM attempts
               WHERE attempt_id = ? AND operation_id = 'op-1'""",
            (attempt_id,),
        ).fetchone()
        if (
            row is None
            or row[0] not in {"claimed", "unknown"}
            or row[1] != attempt_id
            or attempt is None
            or attempt[0] != token
            or attempt[1] not in {"claimed", "unknown"}
        ):
            connection.rollback()
            return False
        connection.execute(
            "UPDATE operations SET state = 'delivered', updated_at = 3 "
            "WHERE operation_id = 'op-1' AND current_attempt_id = ?",
            (attempt_id,),
        )
        connection.execute(
            "UPDATE attempts SET state = 'delivered' WHERE attempt_id = ?",
            (attempt_id,),
        )
        connection.execute(
            "INSERT INTO events(operation_id, attempt_id, kind) VALUES (?, ?, ?)",
            ("op-1", attempt_id, "delivered"),
        )
        connection.commit()
        return True


def attest_not_sent(path: str, attempt_id: str, token: str) -> bool:
    """Model a separately trusted, definitive proof that no request was sent."""
    with closing(connect(path)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT state, current_attempt_id FROM operations
               WHERE operation_id = 'op-1'"""
        ).fetchone()
        attempt = connection.execute(
            "SELECT claim_token, state FROM attempts WHERE attempt_id = ?",
            (attempt_id,),
        ).fetchone()
        if (
            row != ("claimed", attempt_id)
            or attempt is None
            or attempt != (token, "claimed")
        ):
            connection.rollback()
            return False
        connection.execute(
            "UPDATE operations SET state = 'pending', "
            "current_attempt_id = NULL, updated_at = 4 "
            "WHERE operation_id = 'op-1' AND current_attempt_id = ?",
            (attempt_id,),
        )
        connection.execute(
            "UPDATE attempts SET state = 'not_sent' WHERE attempt_id = ?",
            (attempt_id,),
        )
        connection.execute(
            "INSERT INTO events(operation_id, attempt_id, kind) VALUES (?, ?, ?)",
            ("op-1", attempt_id, "definitive_not_sent"),
        )
        connection.commit()
        return True


def snapshot(path: str) -> dict[str, Any]:
    with closing(connect(path)) as connection:
        operation = connection.execute(
            "SELECT state, current_attempt_id FROM operations WHERE operation_id='op-1'"
        ).fetchone()
        attempts = connection.execute(
            "SELECT attempt_id, state FROM attempts ORDER BY rowid"
        ).fetchall()
        events = connection.execute(
            "SELECT attempt_id, kind FROM events ORDER BY event_id"
        ).fetchall()
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    return {
        "operation": operation,
        "attempts": attempts,
        "events": events,
        "integrity": integrity,
    }


def expiry_worker(path: str, attempt_id: str, barrier: Any, results: Any) -> None:
    barrier.wait()
    results.put(("expiry", expire_claim(path, attempt_id, now=2)))


def outcome_worker(
    path: str, attempt_id: str, token: str, barrier: Any, results: Any
) -> None:
    barrier.wait()
    results.put(("outcome", record_delivered(path, attempt_id, token)))


def ordered_checks(root: Path) -> None:
    path = root / "ordered.sqlite"
    initialize(path)
    first = claim(path, "worker-a", lease_until=1)
    assert first is not None
    attempt_a, token_a = first
    assert expire_claim(str(path), attempt_a, now=2)
    assert snapshot(str(path))["operation"] == ("unknown", attempt_a)
    assert record_delivered(str(path), attempt_a, token_a)
    assert not claim(path, "worker-b", lease_until=10)
    result = snapshot(str(path))
    assert result["operation"] == ("delivered", attempt_a)
    assert result["attempts"] == [(attempt_a, "delivered")]
    assert result["integrity"] == "ok"

    second_path = root / "superseded.sqlite"
    initialize(second_path)
    first = claim(second_path, "worker-a", lease_until=1)
    assert first is not None
    old_attempt, old_token = first
    assert attest_not_sent(str(second_path), old_attempt, old_token)
    second = claim(second_path, "worker-b", lease_until=10)
    assert second is not None
    new_attempt, new_token = second
    assert not record_delivered(str(second_path), old_attempt, old_token)
    assert snapshot(str(second_path))["operation"] == ("claimed", new_attempt)
    assert record_delivered(str(second_path), new_attempt, new_token)
    result = snapshot(str(second_path))
    assert result["operation"] == ("delivered", new_attempt)
    assert result["attempts"] == [
        (old_attempt, "not_sent"),
        (new_attempt, "delivered"),
    ]
    assert result["integrity"] == "ok"


def race_once(root: Path, index: int) -> dict[str, Any]:
    path = root / f"race-{index}.sqlite"
    initialize(path)
    claim_result = claim(path, "worker-a", lease_until=1)
    assert claim_result is not None
    attempt_id, token = claim_result

    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    expiry = context.Process(
        target=expiry_worker, args=(str(path), attempt_id, barrier, results)
    )
    outcome = context.Process(
        target=outcome_worker,
        args=(str(path), attempt_id, token, barrier, results),
    )
    expiry.start()
    outcome.start()
    expiry.join(timeout=15)
    outcome.join(timeout=15)
    assert not expiry.is_alive() and not outcome.is_alive()
    assert expiry.exitcode == 0 and outcome.exitcode == 0
    observed = {results.get(timeout=5)[0], results.get(timeout=5)[0]}
    assert observed == {"expiry", "outcome"}

    result = snapshot(str(path))
    assert result["operation"] == ("delivered", attempt_id), result
    assert result["attempts"] == [(attempt_id, "delivered")], result
    assert result["integrity"] == "ok", result
    assert not claim(path, "worker-b", lease_until=10)
    return result


def run(rounds: int) -> None:
    with tempfile.TemporaryDirectory(prefix="outbox-late-outcome-") as folder:
        root = Path(folder)
        ordered_checks(root)
        for index in range(rounds):
            race_once(root, index)
    print(
        f"PASS: 2 ordered scenarios + {rounds} independent-process "
        "expiry/outcome races; same-attempt reconciliation only; "
        "integrity_check=ok"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=25)
    args = parser.parse_args()
    if args.rounds < 1 or args.rounds > 1000:
        parser.error("--rounds must be between 1 and 1000")
    run(args.rounds)


if __name__ == "__main__":
    main()
