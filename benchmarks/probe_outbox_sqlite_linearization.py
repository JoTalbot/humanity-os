"""SQLite-backed research probe for Outbox claim/revocation linearization.

This is a disposable schema, not the application's Outbox store.
"""
from __future__ import annotations

import argparse
import multiprocessing
import pathlib
from queue import Empty
import sqlite3
import tempfile

SCHEMA = """
CREATE TABLE capability (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    revocation_seq INTEGER NOT NULL CHECK (revocation_seq >= 0)
);
CREATE TABLE operation (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL,
    attempt_id TEXT
);
CREATE TABLE attempt (
    id TEXT PRIMARY KEY,
    operation_id INTEGER NOT NULL REFERENCES operation(id)
);
CREATE TABLE event (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id INTEGER NOT NULL,
    kind TEXT NOT NULL
);
"""


def connect(database: str | pathlib.Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(database), timeout=10)
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize(database: str | pathlib.Path) -> None:
    with connect(database) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT INTO capability(id, active, revocation_seq) VALUES (1, 1, 0)"
        )
        connection.execute(
            "INSERT INTO operation(id, state, attempt_id) VALUES (1, 'pending', NULL)"
        )


def claim(database: str | pathlib.Path) -> bool:
    connection = connect(database)
    try:
        connection.execute("BEGIN IMMEDIATE")
        active = connection.execute(
            "SELECT active FROM capability WHERE id = 1"
        ).fetchone()[0]
        state = connection.execute(
            "SELECT state FROM operation WHERE id = 1"
        ).fetchone()[0]
        if not active or state != "pending":
            connection.rollback()
            return False
        connection.execute(
            "INSERT INTO attempt(id, operation_id) VALUES ('attempt-1', 1)"
        )
        connection.execute(
            "UPDATE operation SET state = 'claimed', attempt_id = 'attempt-1' WHERE id = 1"
        )
        connection.execute(
            "INSERT INTO event(operation_id, kind) VALUES (1, 'claimed')"
        )
        connection.commit()
        return True
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def revoke(database: str | pathlib.Path) -> None:
    connection = connect(database)
    try:
        connection.execute("BEGIN IMMEDIATE")
        changed = connection.execute(
            "UPDATE capability SET active = 0, revocation_seq = revocation_seq + 1 "
            "WHERE id = 1 AND active = 1"
        ).rowcount
        if changed:
            connection.execute(
                "UPDATE operation SET state = 'unknown' WHERE id = 1 AND state = 'claimed'"
            )
            connection.execute(
                "INSERT INTO event(operation_id, kind) VALUES (1, 'revoked')"
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def snapshot(database: str | pathlib.Path) -> dict[str, object]:
    with connect(database) as connection:
        capability = connection.execute(
            "SELECT active, revocation_seq FROM capability WHERE id = 1"
        ).fetchone()
        operation = connection.execute(
            "SELECT state, attempt_id FROM operation WHERE id = 1"
        ).fetchone()
        attempts = connection.execute(
            "SELECT id, operation_id FROM attempt ORDER BY id"
        ).fetchall()
        events = connection.execute(
            "SELECT kind FROM event ORDER BY sequence"
        ).fetchall()
    return {
        "active": capability[0],
        "revocation_seq": capability[1],
        "state": operation[0],
        "attempt_id": operation[1],
        "attempts": attempts,
        "events": [row[0] for row in events],
    }


def _contender(database: str, action: str, start, results) -> None:
    start.wait()
    if action == "claim":
        results.send(("claim", claim(database)))
    else:
        revoke(database)
        results.send(("revoke", True))


def _attempt_cleanup(action, errors):
    """Run one cleanup action without preventing later sibling cleanup."""
    try:
        return True, action()
    except Exception as error:  # noqa: BLE001 - cleanup must isolate arbitrary per-child failures
        errors.append(error)
        return False, None


def _cleanup_processes(workers, result_pipes) -> None:
    """Bound child cleanup and close every per-worker pipe endpoint."""
    cleanup_errors = []
    unreaped = []
    started = []

    for worker in workers:
        succeeded, pid = _attempt_cleanup(lambda: worker.pid, cleanup_errors)
        if succeeded and pid is not None:
            started.append(worker)

    # First signal every live child. A failure for one child must not skip siblings.
    for worker in started:
        succeeded, alive = _attempt_cleanup(worker.is_alive, cleanup_errors)
        if not succeeded or alive:
            _attempt_cleanup(worker.terminate, cleanup_errors)

    join_failures = set()
    for worker in started:
        succeeded, _ = _attempt_cleanup(
            lambda: worker.join(timeout=0.5), cleanup_errors
        )
        if not succeeded:
            join_failures.add(id(worker))

    survivors = []
    final_join_targets = []
    for worker in started:
        succeeded, alive = _attempt_cleanup(worker.is_alive, cleanup_errors)
        if not succeeded or alive:
            # If liveness cannot be established, attempt the stronger stop.
            survivors.append(worker)
            final_join_targets.append(worker)
        elif id(worker) in join_failures:
            # A failed first join still needs a second reap attempt if already dead.
            final_join_targets.append(worker)

    for worker in survivors:
        _attempt_cleanup(worker.kill, cleanup_errors)

    for worker in final_join_targets:
        _attempt_cleanup(lambda: worker.join(timeout=1.0), cleanup_errors)
        succeeded, alive = _attempt_cleanup(worker.is_alive, cleanup_errors)
        if not succeeded or alive:
            pid_ok, pid = _attempt_cleanup(lambda: worker.pid, cleanup_errors)
            unreaped.append(pid if pid_ok else "<unknown>")

    # multiprocessing.Queue has an unbounded feeder-thread join. A one-round
    # diagnostic pipe has no feeder thread and therefore no hidden join wait.
    for result_reader, result_writer in result_pipes:
        _attempt_cleanup(result_reader.close, cleanup_errors)
        _attempt_cleanup(result_writer.close, cleanup_errors)

    if unreaped:
        cleanup_errors.append(
            RuntimeError(f"contention workers survived terminate/kill cleanup: {unreaped}")
        )
    if cleanup_errors:
        raise RuntimeError(
            f"contention worker cleanup had {len(cleanup_errors)} error(s)"
        ) from cleanup_errors[0]


def run_contention(
    rounds: int = 12, *, result_timeout: float = 15, contender=None
) -> dict[str, int]:
    """Race independent processes; always reap children, including on timeout."""
    if rounds < 1:
        raise ValueError("rounds must be positive")
    if result_timeout <= 0:
        raise ValueError("result_timeout must be positive")
    context = multiprocessing.get_context("fork")
    process_target = _contender if contender is None else contender
    claim_wins = 0
    revoke_wins = 0
    with tempfile.TemporaryDirectory(prefix="outbox-revocation-") as directory:
        for index in range(rounds):
            database = str(pathlib.Path(directory) / f"race-{index}.sqlite")
            initialize(database)
            start = context.Event()
            actions = ("claim", "revoke") if index % 2 == 0 else ("revoke", "claim")
            result_pipes = [context.Pipe(duplex=False) for _ in actions]
            workers = [
                context.Process(
                    target=process_target,
                    args=(database, action, start, result_pipes[position][1]),
                )
                for position, action in enumerate(actions)
            ]
            try:
                for worker in workers:
                    worker.start()
                for _, result_writer in result_pipes:
                    result_writer.close()
                start.set()
                outcomes = []
                for result_reader, _ in result_pipes:
                    if not result_reader.poll(result_timeout):
                        raise Empty
                    outcomes.append(result_reader.recv())
                for worker in workers:
                    worker.join(timeout=result_timeout)
                    if worker.is_alive():
                        raise RuntimeError("contention worker did not exit")
                    if worker.exitcode != 0:
                        raise RuntimeError(
                            f"contention worker exited {worker.exitcode}"
                        )
                state = snapshot(database)
                if state["active"] != 0 or state["revocation_seq"] != 1:
                    raise AssertionError(f"revocation not durable: {state}")
                if state["state"] == "pending":
                    if state["attempts"] or state["events"] != ["revoked"]:
                        raise AssertionError(f"revoke-first invariant failed: {state}")
                    if dict(outcomes)["claim"] is not False:
                        raise AssertionError(
                            f"claim reported success after revoke: {outcomes}"
                        )
                    revoke_wins += 1
                elif state["state"] == "unknown":
                    if len(state["attempts"]) != 1 or set(state["events"]) != {
                        "claimed",
                        "revoked",
                    }:
                        raise AssertionError(f"claim-first invariant failed: {state}")
                    if dict(outcomes)["claim"] is not True:
                        raise AssertionError(f"claim-first result missing: {outcomes}")
                    if claim(database) is not False:
                        raise AssertionError(
                            "post-revocation replay unexpectedly claimed"
                        )
                    replay_state = snapshot(database)
                    if (
                        replay_state["attempts"] != state["attempts"]
                        or replay_state["events"] != state["events"]
                    ):
                        raise AssertionError(
                            f"post-revocation replay mutated state: {replay_state}"
                        )
                    claim_wins += 1
                else:
                    raise AssertionError(f"unsafe terminal state after race: {state}")
            finally:
                _cleanup_processes(workers, result_pipes)
    return {"rounds": rounds, "claim_wins": claim_wins, "revoke_wins": revoke_wins}


def run_probe() -> list[str]:
    traces: list[str] = []
    with tempfile.TemporaryDirectory(prefix="outbox-linearization-") as directory:
        database = pathlib.Path(directory) / "ordered.sqlite"

        initialize(database)
        revoke(database)
        assert claim(database) is False
        state = snapshot(database)
        assert state["state"] == "pending"
        assert state["attempts"] == []
        assert state["events"] == ["revoked"]
        traces.append("revoke -> claim: rejected, no attempt/event")

        database = pathlib.Path(directory) / "claim-first.sqlite"
        initialize(database)
        assert claim(database) is True
        revoke(database)
        state = snapshot(database)
        assert state["state"] == "unknown"
        assert state["attempt_id"] == "attempt-1"
        assert len(state["attempts"]) == 1
        assert set(state["events"]) == {"claimed", "revoked"}
        assert claim(database) is False
        traces.append("claim -> revoke: one attempt becomes unknown; replay fenced")

    return traces


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=12)
    args = parser.parse_args()
    for trace in run_probe():
        print(trace)
    print(f"process contention: {run_contention(args.rounds)}")


if __name__ == "__main__":
    main()
