import sqlite3
from datetime import UTC, datetime

import pytest

from humanity_os.agent_runtime import AgentRuntimeStore
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID


def _history(database):
    with sqlite3.connect(database) as connection:
        return (
            connection.execute("SELECT * FROM agent_runs ORDER BY id").fetchall(),
            connection.execute("SELECT * FROM agent_events ORDER BY id").fetchall(),
        )


def _workspace_database(tmp_path, name):
    database = tmp_path / f"{name}.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )
    return database, store, run_id


def test_missing_ledger_allows_genuine_legacy_bootstrap_event_writes(tmp_path):
    database = tmp_path / "empty-bootstrap.sqlite3"
    store = AgentRuntimeStore(database)
    run_id = store.start_run("researcher", "documents.search", "b" * 64)
    assert run_id


def test_pre_v5_ledger_allows_genuine_legacy_event_writes(tmp_path):
    database = tmp_path / "pre-v5-bootstrap.sqlite3"
    store = AgentRuntimeStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (4, 'legacy_schema', '2026-01-01T00:00:00+00:00')"
        )
    assert store.start_run("researcher", "documents.search", "c" * 64)


@pytest.mark.parametrize("ledger_state", ["empty", "missing", "pre_v5"])
def test_missing_knowledge_table_with_surviving_workspace_identity_tables_denies_event_write(
    tmp_path, ledger_state
):
    database, store, run_id = _workspace_database(tmp_path, ledger_state)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE knowledge")
        if ledger_state == "empty":
            connection.execute("DELETE FROM schema_migrations")
        elif ledger_state == "missing":
            connection.execute("DROP TABLE schema_migrations")
        else:
            connection.execute("DELETE FROM schema_migrations WHERE version >= 5")

        surviving = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"principals", "workspaces", "workspace_memberships"} <= surviving

    before = _history(database)
    with pytest.raises(PermissionError, match="valid resource authorship migration marker"):
        store.finish_run(
            run_id,
            result_digest="d" * 64,
            now=datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC),
        )
    assert _history(database) == before


def test_missing_knowledge_workspace_column_does_not_hide_surviving_identity_markers(tmp_path):
    database, store, run_id = _workspace_database(tmp_path, "missing-workspace-column")
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE knowledge DROP COLUMN workspace_id")
        connection.execute("DELETE FROM schema_migrations WHERE version >= 5")
    before = _history(database)
    with pytest.raises(PermissionError, match="valid resource authorship migration marker"):
        store.finish_run(
            run_id,
            result_digest="e" * 64,
            now=datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC),
        )
    assert _history(database) == before
