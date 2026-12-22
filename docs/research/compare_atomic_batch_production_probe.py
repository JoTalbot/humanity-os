#!/usr/bin/env python3
"""Exercise comparison batch writes against the real migration-005 helpers.

This is a research probe, not a ReasoningEngine integration test. It imports
humanity_os.schema from this checkout and invokes the actual migration/helper.
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from humanity_os import schema  # noqa: E402

WORKSPACE = "workspace:probe"
PRINCIPAL = "principal:probe"


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize_domain_tables(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE workspaces (id TEXT PRIMARY KEY);
        CREATE TABLE principals (id TEXT PRIMARY KEY);
        CREATE TABLE service_identities (id TEXT PRIMARY KEY);
        INSERT INTO workspaces VALUES ('workspace:probe');
        INSERT INTO principals VALUES ('principal:probe');
        """
    )
    for table in schema._RESOURCE_AUTHORSHIP_TABLES:
        if table == "reasoning_runs":
            db.execute(
                """CREATE TABLE reasoning_runs (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                    payload TEXT NOT NULL, workspace_id TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TRIGGER reasoning_runs_no_update BEFORE UPDATE ON reasoning_runs
                   BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END"""
            )
            db.execute(
                """CREATE TRIGGER reasoning_runs_no_delete BEFORE DELETE ON reasoning_runs
                   BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END"""
            )
        elif table == "knowledge_revisions":
            db.execute(
                """CREATE TABLE knowledge_revisions (
                    record_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    workspace_id TEXT NOT NULL
                )"""
            )
        elif table == "document_sources":
            db.execute(
                """CREATE TABLE document_sources (
                    document_id TEXT NOT NULL, workspace_id TEXT NOT NULL
                )"""
            )
        else:
            db.execute(
                f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL)'
            )


def apply_real_authorship_migration(db: sqlite3.Connection) -> None:
    migrated = schema._migration_005_resource_authorship(db)
    assert migrated is True, "production migration 005 did not apply"
    db.commit()


def persist_batch(
    db: sqlite3.Connection,
    runs: list[tuple[str, str, str]],
    *,
    fail_after: int | None = None,
) -> None:
    with db:
        for index, (run_id, created_at, payload) in enumerate(runs, start=1):
            db.execute(
                """INSERT INTO reasoning_runs(id, created_at, payload, workspace_id)
                   VALUES (?, ?, ?, ?)""",
                (run_id, created_at, payload, WORKSPACE),
            )
            recorded = schema.record_resource_authorship(
                db,
                resource_type="reasoning_runs",
                resource_id=run_id,
                workspace_id=WORKSPACE,
                actor_kind="human",
                actor_id=PRINCIPAL,
                visibility="workspace",
                created_at=created_at,
            )
            assert recorded is True, "production helper did not record authorship"
            if fail_after == index:
                raise sqlite3.OperationalError("injected batch failure")


def counts(db: sqlite3.Connection) -> tuple[int, int]:
    return (
        db.execute("SELECT count(*) FROM reasoning_runs").fetchone()[0],
        db.execute(
            "SELECT count(*) FROM resource_authorship "
            "WHERE resource_type = 'reasoning_runs'"
        ).fetchone()[0],
    )


def main() -> None:
    runs = [
        ("run-a", "2026-12-22T15:00:00+00:00", '{"root":"A"}'),
        ("run-b", "2026-12-22T15:00:01+00:00", '{"root":"B"}'),
        ("run-c", "2026-12-22T15:00:02+00:00", '{"root":"C"}'),
    ]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "probe.sqlite"
        with closing(connect(path)) as db:
            initialize_domain_tables(db)
            apply_real_authorship_migration(db)

            try:
                persist_batch(db, runs, fail_after=2)
            except sqlite3.OperationalError as error:
                assert "injected" in str(error)
            else:
                raise AssertionError("failure injection did not fire")
            assert counts(db) == (0, 0), counts(db)

            persist_batch(db, runs)
            assert counts(db) == (3, 3), counts(db)

            try:
                db.execute(
                    "UPDATE reasoning_runs SET payload = '{}' WHERE id = 'run-a'"
                )
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError("reasoning_runs append-only trigger did not fire")

            try:
                db.execute(
                    """UPDATE resource_authorship SET actor_id = 'principal:other'
                       WHERE resource_type = 'reasoning_runs' AND resource_id = 'run-a'"""
                )
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError("production authorship identity guard did not fire")

            try:
                schema.record_resource_authorship(
                    db,
                    resource_type="reasoning_runs",
                    resource_id="bad-run",
                    workspace_id=WORKSPACE,
                    actor_kind="human",
                    actor_id="principal:missing",
                    visibility="workspace",
                )
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError(
                    "production actor-existence trigger accepted unknown principal"
                )
            assert counts(db) == (3, 3)

        # The production migration must fail closed when its required legacy
        # domain tables are incomplete; it must not install a partial registry.
        with closing(sqlite3.connect(":memory:")) as incomplete:
            incomplete.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
            assert schema._migration_005_resource_authorship(incomplete) is False
            exists = incomplete.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type='table' AND name='resource_authorship'"
            ).fetchone()
            assert exists is None

    print("PASS: actual migration 005 installed the authorship registry")
    print("PASS: actual record_resource_authorship helper participated in the batch")
    print("PASS: injected failure rolled back all run + authorship rows")
    print("PASS: successful batch committed 3 runs + 3 authorship rows")
    print("PASS: append-only and production authorship identity guards remained active")
    print("PASS: production actor trigger rejected an unknown principal")
    print("PASS: migration 005 failed closed with incomplete prerequisite tables")


if __name__ == "__main__":
    main()
