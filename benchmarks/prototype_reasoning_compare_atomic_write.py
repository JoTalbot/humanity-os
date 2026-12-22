"""SQLite proof: reasoning comparison writes and authorship roll back as one batch.

Run: python benchmarks/prototype_reasoning_compare_atomic_write.py
This is a storage-semantics fixture, not an adapter wired into HUMANITY OS.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def setup(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE reasoning_runs (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            payload TEXT NOT NULL
        );
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            actor_kind TEXT NOT NULL,
            actor_id TEXT,
            PRIMARY KEY(resource_type, resource_id),
            FOREIGN KEY(resource_id) REFERENCES reasoning_runs(id)
        );
        CREATE TRIGGER fail_second_authorship
        BEFORE INSERT ON resource_authorship
        WHEN NEW.resource_id = 'run-2'
        BEGIN
            SELECT RAISE(ABORT, 'injected authorship failure');
        END;
        """
    )


def persist_batch(db: sqlite3.Connection, run_ids: list[str]) -> None:
    # The caller owns one explicit transaction for both payload and provenance.
    with db:
        for run_id in run_ids:
            db.execute(
                "INSERT INTO reasoning_runs VALUES (?, ?, ?)",
                (run_id, "workspace:test", "{}"),
            )
            db.execute(
                """INSERT INTO resource_authorship
                   VALUES ('reasoning_runs', ?, ?, 'human', 'principal:test')""",
                (run_id, "workspace:test"),
            )


def counts(db: sqlite3.Connection) -> tuple[int, int]:
    return (
        db.execute("SELECT count(*) FROM reasoning_runs").fetchone()[0],
        db.execute("SELECT count(*) FROM resource_authorship").fetchone()[0],
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "atomicity.sqlite"
        with connect(path) as db:
            setup(db)
            try:
                persist_batch(db, ["run-1", "run-2", "run-3"])
            except sqlite3.IntegrityError as exc:
                assert "injected authorship failure" in str(exc)
            else:
                raise AssertionError("injected failure did not fire")
            assert counts(db) == (0, 0), counts(db)

            # Remove the fixture fault and prove successful payload+authorship parity.
            db.execute("DROP TRIGGER fail_second_authorship")
            persist_batch(db, ["run-a", "run-b", "run-c"])
            assert counts(db) == (3, 3), counts(db)
            assert db.execute(
                """SELECT count(*) FROM reasoning_runs r
                   LEFT JOIN resource_authorship a
                     ON a.resource_type='reasoning_runs'
                    AND a.resource_id=r.id
                   WHERE a.resource_id IS NULL"""
            ).fetchone()[0] == 0
    print("PASS: injected mid-batch failure leaves zero rows; successful batch commits payload and authorship together")


if __name__ == "__main__":
    main()
