"""Synthetic SQLite probe for parent-step completion versus Outbox claims.

Disposable schema only. This is not HUMANITY OS production storage.
"""
from __future__ import annotations

import argparse
import multiprocessing
import pathlib
import sqlite3
import tempfile


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE execution (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL CHECK (state IN ('active', 'completed', 'cancelled'))
);
CREATE TABLE step (
    execution_id INTEGER NOT NULL REFERENCES execution(id),
    step_index INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('leased', 'completed', 'cancelled')),
    PRIMARY KEY (execution_id, step_index)
);
CREATE TABLE operation (
    id INTEGER PRIMARY KEY,
    execution_id INTEGER NOT NULL,
    step_index INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (
        state IN ('pending', 'claimed', 'unknown', 'delivered', 'failed', 'cancelled')
    ),
    FOREIGN KEY (execution_id, step_index)
        REFERENCES step(execution_id, step_index)
);
CREATE TABLE event (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    operation_id INTEGER
);
"""


def connect(database: str | pathlib.Path) -> sqlite3.Connection:
    db = sqlite3.connect(str(database), timeout=10)
    db.execute("PRAGMA busy_timeout=10000")
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize(database: str | pathlib.Path, operations: int = 1) -> None:
    with connect(database) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO execution VALUES (1, 'active')")
        db.execute("INSERT INTO step VALUES (1, 0, 'leased')")
        db.executemany(
            "INSERT INTO operation(id, execution_id, step_index, state) "
            "VALUES (?, 1, 0, 'pending')",
            ((i,) for i in range(1, operations + 1)),
        )


def claim(database: str) -> bool:
    with connect(database) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """
            SELECT o.id
            FROM operation AS o
            JOIN execution AS e ON e.id = o.execution_id
            JOIN step AS s
              ON s.execution_id = o.execution_id
             AND s.step_index = o.step_index
            WHERE o.state = 'pending'
              AND e.state = 'active'
              AND s.state = 'leased'
            ORDER BY o.id LIMIT 1
            """
        ).fetchone()
        if row is None:
            db.rollback()
            return False
        changed = db.execute(
            """
            UPDATE operation SET state = 'claimed'
            WHERE id = ? AND state = 'pending'
              AND EXISTS (
                SELECT 1 FROM execution e
                JOIN step s ON s.execution_id = e.id
                WHERE e.id = operation.execution_id
                  AND e.state = 'active'
                  AND s.step_index = operation.step_index
                  AND s.state = 'leased'
              )
            """,
            (row[0],),
        ).rowcount
        if changed != 1:
            db.rollback()
            return False
        db.execute("INSERT INTO event(kind, operation_id) VALUES ('claimed', ?)", (row[0],))
        db.commit()
        return True


def complete_step(database: str) -> bool:
    with connect(database) as db:
        db.execute("BEGIN IMMEDIATE")
        parent = db.execute(
            """
            SELECT e.state, s.state
            FROM execution e JOIN step s ON s.execution_id = e.id
            WHERE e.id = 1 AND s.step_index = 0
            """
        ).fetchone()
        if parent != ("active", "leased"):
            db.rollback()
            return False
        unresolved = db.execute(
            """
            SELECT COUNT(*) FROM operation
            WHERE execution_id = 1 AND step_index = 0
              AND state IN ('pending', 'claimed', 'unknown')
            """
        ).fetchone()[0]
        failed = db.execute(
            """
            SELECT COUNT(*) FROM operation
            WHERE execution_id = 1 AND step_index = 0 AND state = 'failed'
            """
        ).fetchone()[0]
        if unresolved or failed:
            db.rollback()
            return False
        db.execute(
            "UPDATE step SET state = 'completed' "
            "WHERE execution_id = 1 AND step_index = 0"
        )
        remaining = db.execute(
            "SELECT COUNT(*) FROM step WHERE execution_id = 1 AND state != 'completed'"
        ).fetchone()[0]
        if remaining == 0:
            db.execute(
                "UPDATE execution SET state = 'completed' "
                "WHERE id = 1 AND state = 'active'"
            )
        db.execute("INSERT INTO event(kind) VALUES ('step_completed')")
        db.commit()
        return True


def snapshot(database: str) -> dict[str, object]:
    with connect(database) as db:
        execution = db.execute("SELECT state FROM execution WHERE id=1").fetchone()[0]
        step = db.execute(
            "SELECT state FROM step WHERE execution_id=1 AND step_index=0"
        ).fetchone()[0]
        operations = db.execute(
            "SELECT id, state FROM operation ORDER BY id"
        ).fetchall()
        events = db.execute(
            "SELECT kind, operation_id FROM event ORDER BY sequence"
        ).fetchall()
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    return {
        "execution": execution,
        "step": step,
        "operations": operations,
        "events": events,
        "integrity": integrity,
    }


def _worker(database: str, action: str, start, results) -> None:
    start.wait()
    result = claim(database) if action == "claim" else complete_step(database)
    results.put((action, result))


def run_contention(rounds: int = 20, timeout: float = 15) -> dict[str, int]:
    if rounds < 1 or timeout <= 0:
        raise ValueError("rounds and timeout must be positive")
    context = multiprocessing.get_context("fork")
    claim_wins = complete_wins = 0
    with tempfile.TemporaryDirectory(prefix="outbox-parent-race-") as directory:
        for index in range(rounds):
            database = str(pathlib.Path(directory) / f"race-{index}.sqlite")
            initialize(database)
            start, results = context.Event(), context.Queue()
            workers = [
                context.Process(
                    target=_worker,
                    args=(database, action, start, results),
                )
                for action in ("claim", "complete")
            ]
            try:
                for worker in workers:
                    worker.start()
                start.set()
                outcomes = dict(results.get(timeout=timeout) for _ in workers)
                for worker in workers:
                    worker.join(timeout)
                    if worker.is_alive() or worker.exitcode != 0:
                        raise RuntimeError(
                            f"worker failed: pid={worker.pid}, exit={worker.exitcode}"
                        )
                state = snapshot(database)
                if state["integrity"] != "ok":
                    raise AssertionError(state)
                if outcomes["complete"] is not False:
                    raise AssertionError(
                        f"step completed with unresolved operation: {outcomes}, {state}"
                    )
                if state["execution"] != "active" or state["step"] != "leased":
                    raise AssertionError(
                        f"parent advanced despite unresolved operation: {state}"
                    )
                if outcomes["claim"]:
                    if state["operations"] != [(1, "claimed")] or state["events"] != [
                        ("claimed", 1)
                    ]:
                        raise AssertionError(f"claim winner snapshot invalid: {state}")
                    claim_wins += 1
                else:
                    raise AssertionError(
                        f"pending operation was not claimable: {outcomes}, {state}"
                    )
            finally:
                started_workers = [worker for worker in workers if worker.pid is not None]
                for worker in started_workers:
                    if worker.is_alive():
                        worker.terminate()
                for worker in started_workers:
                    worker.join(timeout=1)
                    if worker.is_alive():
                        worker.kill()
                        worker.join(timeout=1)
                results.close()
                results.join_thread()
    return {
        "rounds": rounds,
        "claim_wins": claim_wins,
        "completion_wins": complete_wins,
    }


def run_ordered_cases() -> list[str]:
    traces = []
    with tempfile.TemporaryDirectory(prefix="outbox-parent-cases-") as directory:
        db = str(pathlib.Path(directory) / "cases.sqlite")
        initialize(db, operations=2)
        assert complete_step(db) is False
        assert snapshot(db)["step"] == "leased"
        traces.append("pending operation -> completion rejected")

        assert claim(db) is True
        assert complete_step(db) is False
        state = snapshot(db)
        assert state["execution"] == "active" and state["step"] == "leased"
        assert state["operations"] == [(1, "claimed"), (2, "pending")]
        traces.append("claimed + pending operations -> completion rejected")

        with connect(db) as connection:
            connection.execute("UPDATE operation SET state='delivered' WHERE id=1")
            connection.execute("UPDATE operation SET state='delivered' WHERE id=2")
        assert complete_step(db) is True
        state = snapshot(db)
        assert state["execution"] == "completed" and state["step"] == "completed"
        assert state["integrity"] == "ok"
        traces.append("all operations delivered -> step and execution complete")

        db2 = str(pathlib.Path(directory) / "terminal-parent.sqlite")
        initialize(db2)
        with connect(db2) as connection:
            connection.execute("UPDATE step SET state='completed'")
            connection.execute("UPDATE execution SET state='completed'")
        assert claim(db2) is False
        assert snapshot(db2)["operations"] == [(1, "pending")]
        traces.append("terminal parent -> claim rejected, operation unchanged")
    return traces


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()
    for trace in run_ordered_cases():
        print(trace)
    print(f"independent-process race: {run_contention(args.rounds)}")


if __name__ == "__main__":
    main()
