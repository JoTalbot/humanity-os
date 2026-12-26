"""SQLite proof: comparison payloads and production-shaped authorship rows commit together.

Run: python benchmarks/prototype_reasoning_compare_atomic_write.py
This is a storage-semantics fixture, not an adapter wired into HUMANITY OS.
"""
from __future__ import annotations

import sqlite3
import tempfile
from datetime import UTC, datetime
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
            created_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            workspace_id TEXT NOT NULL
        );
        -- Match the production resource_authorship shape relevant to this write:
        -- its primary key is (resource_type, resource_id); there is no FK from
        -- resource_id back to a domain table.
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            actor_kind TEXT NOT NULL CHECK (actor_kind IN ('human', 'service', 'system')),
            actor_id TEXT,
            visibility TEXT NOT NULL CHECK (visibility IN ('personal_private', 'workspace')),
            created_at TEXT NOT NULL,
            PRIMARY KEY(resource_type, resource_id),
            CHECK (
                (actor_kind IN ('human', 'service') AND actor_id IS NOT NULL)
                OR (actor_kind = 'system' AND actor_id IS NULL)
            )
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
    # The caller owns one transaction for every payload and its provenance row.
    with db:
        for run_id in run_ids:
            created_at = datetime.now(UTC).isoformat()
            db.execute(
                "INSERT INTO reasoning_runs VALUES (?, ?, ?, ?)",
                (run_id, created_at, "{}", "workspace:test"),
            )
            db.execute(
                """INSERT INTO resource_authorship
                   VALUES ('reasoning_runs', ?, ?, 'human', 'principal:test',
                           'workspace', ?)""",
                (run_id, "workspace:test", created_at),
            )


def counts(db: sqlite3.Connection) -> tuple[int, int]:
    return (
        db.execute("SELECT count(*) FROM reasoning_runs").fetchone()[0],
        db.execute("SELECT count(*) FROM resource_authorship").fetchone()[0],
    )


def assert_no_orphaned_authorship(db: sqlite3.Connection) -> None:
    orphaned = db.execute(
        """SELECT count(*) FROM resource_authorship a
           LEFT JOIN reasoning_runs r
             ON r.id = a.resource_id AND a.resource_type = 'reasoning_runs'
           WHERE a.resource_type = 'reasoning_runs' AND r.id IS NULL"""
    ).fetchone()[0]
    assert orphaned == 0, f"{orphaned} orphaned authorship rows"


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
            assert_no_orphaned_authorship(db)
    print(
        "PASS: injected mid-batch failure leaves zero rows; "
        "successful batch commits payload and authorship together"
    )


if __name__ == "__main__":
    main()
