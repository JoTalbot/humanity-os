#!/usr/bin/env python3



"""Research-only SQLite model for Outbox lifecycle transition races.

This is a synthetic state machine, not HUMANITY OS production code. It uses
independent SQLite connections from competing threads and BEGIN IMMEDIATE to
exercise transaction serialization. No provider, network, worker, or runtime
integration is present.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import threading
<<<<<<< HEAD
from pathlib import Path
from typing import Callable
=======
from collections.abc import Callable
from pathlib import Path
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE executions (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('running', 'cancelled'))
);
CREATE TABLE steps (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL REFERENCES executions(id),
    status TEXT NOT NULL CHECK (status IN ('leased', 'completed', 'cancelled'))
);
CREATE TABLE operations (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL REFERENCES executions(id),
    step_id TEXT NOT NULL REFERENCES steps(id),
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'claimed', 'unknown', 'delivered', 'cancelled', 'failed')
    ),
    claim_token TEXT
);
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id TEXT,
    event_type TEXT NOT NULL
);
"""


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=10000")
    return db


def setup(path: Path) -> None:
    with connect(path) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO executions VALUES ('exec-1', 'running')")
        db.execute("INSERT INTO steps VALUES ('step-1', 'exec-1', 'leased')")
        db.execute(
            "INSERT INTO operations VALUES ('op-1', 'exec-1', 'step-1', 'pending', NULL)"
        )


def claim(path: Path) -> bool:
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE operations SET status='claimed', claim_token='claim-1' "
            "WHERE id='op-1' AND status='pending' "
            "AND EXISTS (SELECT 1 FROM executions e JOIN steps s "
            "ON s.execution_id=e.id WHERE e.id=operations.execution_id "
            "AND s.id=operations.step_id AND e.status='running' "
            "AND s.status='leased')"
        ).rowcount
        if changed:
            db.execute("INSERT INTO events(operation_id,event_type) VALUES('op-1','claimed')")
        db.commit()
        return changed == 1


def cancel_execution(path: Path) -> None:
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "UPDATE executions SET status='cancelled' "
            "WHERE id='exec-1' AND status='running'"
        )
        db.execute(
            "UPDATE operations SET status='cancelled' "
            "WHERE execution_id='exec-1' AND status='pending'"
        )
        db.execute(
            "UPDATE operations SET status='unknown', claim_token=NULL "
            "WHERE execution_id='exec-1' AND status='claimed'"
        )
        db.execute(
            "UPDATE steps SET status='cancelled' "
            "WHERE execution_id='exec-1' AND status='leased'"
        )
        db.execute(
            "INSERT INTO events(operation_id,event_type) "
            "SELECT id, 'cancel_reconciled_' || status FROM operations "
            "WHERE execution_id='exec-1' AND status IN ('cancelled','unknown')"
        )
        db.commit()


def complete_step(path: Path) -> bool:
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        unresolved = db.execute(
            "SELECT 1 FROM operations WHERE step_id='step-1' "
            "AND status NOT IN ('delivered','cancelled') LIMIT 1"
        ).fetchone()
        if unresolved:
            db.rollback()
            return False
        changed = db.execute(
            "UPDATE steps SET status='completed' WHERE id='step-1' "
            "AND status='leased' AND EXISTS (SELECT 1 FROM executions "
            "WHERE id='exec-1' AND status='running')"
        ).rowcount
        if changed:
            db.execute("INSERT INTO events(event_type) VALUES('step_completed')")
        db.commit()
        return changed == 1


def snapshot(path: Path) -> dict[str, object]:
    with connect(path) as db:
        execution = db.execute("SELECT status FROM executions").fetchone()["status"]
        step = db.execute("SELECT status FROM steps").fetchone()["status"]
        operation = db.execute(
            "SELECT status, claim_token FROM operations"
        ).fetchone()
<<<<<<< HEAD
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        events = [
            row["event_type"]
            for row in db.execute(
                "SELECT event_type FROM events ORDER BY id"
            ).fetchall()
        ]
=======
        events = db.execute(
            "SELECT event_type FROM events ORDER BY id"
        ).fetchall()
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225
        return {
            "execution": execution,
            "step": step,
            "operation": operation["status"],
            "claim_token": operation["claim_token"],
<<<<<<< HEAD
            "events": events,
=======
            "events": [row["event_type"] for row in events],
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225
            "integrity": integrity,
        }


def race(path: Path, contenders: list[Callable[[Path], object]]) -> list[object]:
    gate = threading.Barrier(len(contenders))
    results: list[object] = [None] * len(contenders)
<<<<<<< HEAD
    errors: list[BaseException] = []
=======
    errors: list[Exception] = []
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225

    def run(index: int, action: Callable[[Path], object]) -> None:
        try:
            gate.wait(timeout=5)
            results[index] = action(path)
<<<<<<< HEAD
        except BaseException as exc:  # surfaced after all threads have joined
=======
        except Exception as exc:  # surfaced after all threads have joined
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(index, action), daemon=True)
        for index, action in enumerate(contenders)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    if any(thread.is_alive() for thread in threads):
        raise RuntimeError("race contender did not finish")
    if errors:
        raise RuntimeError(f"race contender failed: {errors!r}")
    return results


def run_trials(trials: int) -> dict[str, object]:
    cancel_claim_counts = {"cancelled_before_claim": 0, "claimed_then_unknown": 0}
    completion_claim_counts = {"completion_rejected_claim_won": 0}
    for _ in range(trials):
        with tempfile.TemporaryDirectory(prefix="humanity-outbox-race-") as tmp:
            path = Path(tmp) / "race.sqlite"
            setup(path)
            results = race(path, [claim, cancel_execution])
<<<<<<< HEAD
            state = snapshot(path)
            if not isinstance(results[0], bool) or results[1] is not None:
                raise AssertionError(f"unexpected claim/cancel contender results: {results}")
            claim_succeeded = results[0]
            expected_operation = "unknown" if claim_succeeded else "cancelled"
            expected_events = (
                ["claimed", "cancel_reconciled_unknown"]
                if claim_succeeded
                else ["cancel_reconciled_cancelled"]
            )
            if state["operation"] != expected_operation:
                raise AssertionError(
                    f"claim result does not match terminal operation state: "
                    f"results={results}, state={state}"
                )
            if state["events"] != expected_events:
                raise AssertionError(
                    f"unexpected claim/cancel event sequence: "
                    f"expected={expected_events}, state={state}"
                )
=======
            claim_won, cancel_result = results
            state = snapshot(path)
            if cancel_result is not None:
                raise AssertionError(f"cancellation returned an unexpected result: {results}")
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225
            if state["integrity"] != "ok":
                raise AssertionError(f"SQLite integrity failure: {state}")
            if state["execution"] != "cancelled" or state["step"] != "cancelled":
                raise AssertionError(f"cancellation did not become terminal: {state}")
<<<<<<< HEAD
            if state["operation"] == "cancelled" and state["claim_token"] is None:
                cancel_claim_counts["cancelled_before_claim"] += 1
            elif state["operation"] == "unknown" and state["claim_token"] is None:
                cancel_claim_counts["claimed_then_unknown"] += 1
            else:
                raise AssertionError(f"unsafe cancel/claim terminal state: {state}")
=======
            if claim_won is True:
                expected = {
                    "operation": "unknown",
                    "claim_token": None,
                    "events": ["claimed", "cancel_reconciled_unknown"],
                }
                cancel_claim_counts["claimed_then_unknown"] += 1
            elif claim_won is False:
                expected = {
                    "operation": "cancelled",
                    "claim_token": None,
                    "events": ["cancel_reconciled_cancelled"],
                }
                cancel_claim_counts["cancelled_before_claim"] += 1
            else:
                raise AssertionError(f"claim contender did not return bool: {results}")
            for key, value in expected.items():
                if state[key] != value:
                    raise AssertionError(
                        f"claim result/final snapshot mismatch for {key}: "
                        f"expected {value!r}, got {state[key]!r}; results={results}"
                    )
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225

        with tempfile.TemporaryDirectory(prefix="humanity-outbox-complete-race-") as tmp:
            path = Path(tmp) / "race.sqlite"
            setup(path)
            results = race(path, [complete_step, claim])
            state = snapshot(path)
            if results[0] is not False or results[1] is not True:
                raise AssertionError(f"unexpected completion/claim results: {results}")
<<<<<<< HEAD
            if (
                state["execution"] != "running"
                or state["step"] != "leased"
                or state["operation"] != "claimed"
                or state["claim_token"] != "claim-1"
                or state["events"] != ["claimed"]
            ):
                raise AssertionError(f"unsafe completed-step/claimed-operation state: {state}")
=======
            if state["step"] != "leased" or state["operation"] != "claimed":
                raise AssertionError(f"unsafe completed-step/claimed-operation state: {state}")
            if state["events"] != ["claimed"]:
                raise AssertionError(f"unexpected completion/claim event sequence: {state}")
>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225
            if state["integrity"] != "ok":
                raise AssertionError(f"SQLite integrity failure: {state}")
            completion_claim_counts["completion_rejected_claim_won"] += 1

    return {
        "trials": trials,
        "cancel_vs_claim": cancel_claim_counts,
        "complete_vs_claim": completion_claim_counts,
        "invariants": [
            "terminal execution has no pending or claimed operation",
            "claimed operation is never left under a cancelled parent",
            "claim credentials are cleared when a claimed operation becomes unknown",
            "step completion is rejected while an operation is pending",
            "every trial passes PRAGMA integrity_check",
        ],
        "scope": "synthetic SQLite state machine; not production or provider evidence",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=100)
    args = parser.parse_args()
    if args.trials < 1 or args.trials > 10000:
        parser.error("--trials must be between 1 and 10000")
    print(json.dumps(run_trials(args.trials), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
