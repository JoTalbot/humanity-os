#!/usr/bin/env python3
"""SQLite batch-persistence probe using migration-005 authorship constraints."""
from __future__ import annotations
import sqlite3
import tempfile
from pathlib import Path

WORKSPACE = "workspace:probe"
PRINCIPAL = "principal:probe"

def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    return db

def initialize(path: Path) -> None:
    with connect(path) as db:
        db.executescript("""
            CREATE TABLE workspaces (id TEXT PRIMARY KEY);
            CREATE TABLE principals (id TEXT PRIMARY KEY);
            CREATE TABLE service_identities (id TEXT PRIMARY KEY);
            INSERT INTO workspaces VALUES ('workspace:probe');
            INSERT INTO principals VALUES ('principal:probe');
            CREATE TABLE reasoning_runs (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                workspace_id TEXT NOT NULL REFERENCES workspaces(id)
            );
            CREATE TRIGGER reasoning_runs_no_update BEFORE UPDATE ON reasoning_runs
            BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END;
            CREATE TRIGGER reasoning_runs_no_delete BEFORE DELETE ON reasoning_runs
            BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END;
            CREATE TABLE resource_authorship (
                resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                actor_kind TEXT NOT NULL CHECK (actor_kind IN ('human','service','system')),
                actor_id TEXT,
                visibility TEXT NOT NULL CHECK (visibility IN ('personal_private','workspace')),
                created_at TEXT NOT NULL, PRIMARY KEY (resource_type, resource_id),
                CHECK ((actor_kind IN ('human','service') AND actor_id IS NOT NULL)
                    OR (actor_kind = 'system' AND actor_id IS NULL))
            );
            CREATE TRIGGER resource_authorship_actor_valid_insert
            BEFORE INSERT ON resource_authorship
            WHEN (NEW.actor_kind = 'human' AND NOT EXISTS
                    (SELECT 1 FROM principals WHERE id = NEW.actor_id))
              OR (NEW.actor_kind = 'service' AND NOT EXISTS
                    (SELECT 1 FROM service_identities WHERE id = NEW.actor_id))
            BEGIN SELECT RAISE(ABORT, 'resource author identity does not exist'); END;
            CREATE TRIGGER resource_authorship_identity_immutable
            BEFORE UPDATE ON resource_authorship
            WHEN NEW.resource_type != OLD.resource_type
              OR NEW.resource_id != OLD.resource_id
              OR NEW.workspace_id != OLD.workspace_id
              OR NEW.actor_kind != OLD.actor_kind
              OR NEW.actor_id IS NOT OLD.actor_id
              OR NEW.created_at != OLD.created_at
            BEGIN SELECT RAISE(ABORT, 'resource authorship identity is immutable'); END;
        """)

def record_resource_authorship(db: sqlite3.Connection, resource_id: str, created_at: str) -> None:
    # Mirrors the production human-owner helper call and migration-005 constraints.
    db.execute("""INSERT INTO resource_authorship(
        resource_type, resource_id, workspace_id, actor_kind, actor_id, visibility, created_at
    ) VALUES ('reasoning_runs', ?, ?, 'human', ?, 'workspace', ?)""",
    (resource_id, WORKSPACE, PRINCIPAL, created_at))

def persist_batch(path: Path, runs: list[tuple[str, str, str]], fail_after: int | None = None) -> None:
    with connect(path) as db:
        for index, (run_id, created_at, payload) in enumerate(runs, start=1):
            db.execute("""INSERT INTO reasoning_runs(id, created_at, payload, workspace_id)
                VALUES (?, ?, ?, ?)""", (run_id, created_at, payload, WORKSPACE))
            record_resource_authorship(db, run_id, created_at)
            if fail_after == index:
                raise sqlite3.OperationalError("injected batch failure")

def counts(path: Path) -> tuple[int, int]:
    with connect(path) as db:
        return (db.execute("SELECT count(*) FROM reasoning_runs").fetchone()[0],
                db.execute("SELECT count(*) FROM resource_authorship").fetchone()[0])

def main() -> None:
    runs = [
        ("run-a", "2026-12-22T15:00:00+00:00", '{"root":"A"}'),
        ("run-b", "2026-12-22T15:00:01+00:00", '{"root":"B"}'),
        ("run-c", "2026-12-22T15:00:02+00:00", '{"root":"C"}'),
    ]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "probe.sqlite"
        initialize(path)
        try:
            persist_batch(path, runs, fail_after=2)
        except sqlite3.OperationalError as error:
            assert "injected" in str(error)
        else:
            raise AssertionError("failure injection did not fire")
        assert counts(path) == (0, 0), counts(path)
        persist_batch(path, runs)
        assert counts(path) == (3, 3), counts(path)
        with connect(path) as db:
            for statement in (
                "UPDATE reasoning_runs SET payload = '{}' WHERE id = 'run-a'",
                "UPDATE resource_authorship SET actor_id = 'principal:other' WHERE resource_id = 'run-a'",
            ):
                try:
                    db.execute(statement)
                except sqlite3.IntegrityError:
                    pass
                else:
                    raise AssertionError("append-only/identity guard did not fire")
            try:
                db.execute("""INSERT INTO resource_authorship(
                    resource_type, resource_id, workspace_id, actor_kind, actor_id,
                    visibility, created_at
                ) VALUES ('reasoning_runs', 'bad-run', ?, 'human',
                          'principal:missing', 'workspace', 'now')""", (WORKSPACE,))
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError("unknown human principal was accepted")
        assert counts(path) == (3, 3)
    print("PASS: injected failure rolled back all run + authorship rows")
    print("PASS: successful batch committed 3 runs + 3 authorship rows")
    print("PASS: append-only and authorship identity guards remained active")
    print("PASS: authorship rejected an unknown human principal")

if __name__ == "__main__":
    main()
