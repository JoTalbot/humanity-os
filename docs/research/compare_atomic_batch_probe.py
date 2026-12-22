#!/usr/bin/env python3
"""SQLite transaction probe for all-or-none reasoning comparison persistence.

This is a standard-library experiment, not production HUMANITY OS code. It
models the two append-only tables involved in a reasoning run and injects a
failure between the run row and its authorship row.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize(path: Path) -> None:
    with connect(path) as db:
        db.executescript(
            """
            CREATE TABLE reasoning_runs (
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                workspace_id TEXT NOT NULL
            );
            CREATE TABLE resource_authorship (
                resource_type TEXT NOT NULL,
                resource_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                actor_id TEXT,
                PRIMARY KEY (resource_type, resource_id),
                FOREIGN KEY (resource_id) REFERENCES reasoning_runs(id)
            );
            CREATE TRIGGER reasoning_runs_no_update
            BEFORE UPDATE ON reasoning_runs
            BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END;
            CREATE TRIGGER reasoning_runs_no_delete
            BEFORE DELETE ON reasoning_runs
            BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END;
            """
        )


def persist_one(db: sqlite3.Connection, run: tuple[str, str, str]) -> None:
    run_id, payload, workspace_id = run
    db.execute(
        "INSERT INTO reasoning_runs(id, payload, workspace_id) VALUES (?, ?, ?)",
        run,
    )
    db.execute(
        """INSERT INTO resource_authorship
           (resource_type, resource_id, workspace_id, actor_id)
           VALUES ('reasoning_runs', ?, ?, 'probe-owner')""",
        (run_id, workspace_id),
    )


def persist_batch(
    path: Path, runs: list[tuple[str, str, str]], fail_after: int | None = None
) -> None:
    # Explicit transaction spans both rows for every run. The caller commits
    # once, only after all run and provenance inserts have succeeded.
    with connect(path) as db:
        for index, run in enumerate(runs, start=1):
            persist_one(db, run)
            if fail_after == index:
                raise sqlite3.OperationalError("injected batch failure")


def counts(path: Path) -> tuple[int, int]:
    with connect(path) as db:
        return (
            db.execute("SELECT count(*) FROM reasoning_runs").fetchone()[0],
            db.execute("SELECT count(*) FROM resource_authorship").fetchone()[0],
        )


def main() -> None:
    runs = [
        ("run-a", '{"root":"A"}', "workspace-a"),
        ("run-b", '{"root":"B"}', "workspace-a"),
        ("run-c", '{"root":"C"}', "workspace-a"),
    ]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "probe.sqlite"
        initialize(path)

        # Failure after the second complete run must roll back all six inserts.
        try:
            persist_batch(path, runs, fail_after=2)
        except sqlite3.OperationalError as error:
            assert "injected" in str(error)
        else:
            raise AssertionError("failure injection did not fire")
        assert counts(path) == (0, 0), counts(path)

        # Success publishes all component runs and provenance rows together.
        persist_batch(path, runs)
        assert counts(path) == (3, 3), counts(path)

        # Append-only guards remain effective.
        with connect(path) as db:
            try:
                db.execute("UPDATE reasoning_runs SET payload = '{}' WHERE id = 'run-a'")
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError("append-only update trigger did not fire")
        assert counts(path) == (3, 3), counts(path)

    print("PASS: injected failure rolled back run + authorship rows")
    print("PASS: successful batch committed 3 runs + 3 authorship rows")
    print("PASS: append-only update guard remained active")


if __name__ == "__main__":
    main()
