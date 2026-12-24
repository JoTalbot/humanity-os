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


def _database(tmp_path, name):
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


def test_missing_ledger_allows_legacy_bootstrap_event_writes(tmp_path):
    database = tmp_path / "empty-bootstrap.sqlite3"
    store = AgentRuntimeStore(database)
    run_id = store.start_run("researcher", "documents.search", "b" * 64)
    assert run_id


def test_pre_v5_migration_ledger_allows_legacy_event_writes(tmp_path):
    database = tmp_path / "pre-v5-bootstrap.sqlite3"
    store = AgentRuntimeStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (4, 'legacy_schema', '2026-01-01T00:00:00+00:00')"
        )
    run_id = store.start_run("researcher", "documents.search", "b" * 64)
    assert run_id


@pytest.mark.parametrize("ledger_state", ["v6_only", "wrong_v5", "empty_migrated", "missing_migrated"])
def test_damaged_workspace_migration_history_denies_event_write_without_mutation(
    tmp_path, ledger_state
):
    database, store, run_id = _database(tmp_path, ledger_state)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")
        if ledger_state == "v6_only":
            connection.execute("DELETE FROM schema_migrations WHERE version = 5")
        elif ledger_state == "wrong_v5":
            connection.execute(
                "UPDATE schema_migrations SET name = 'wrong_marker' WHERE version = 5"
            )
            # The migrated fixture already contains version 6. Keep it in place
            # so this case isolates the invalid v5 marker.
        elif ledger_state == "empty_migrated":
            connection.execute("DELETE FROM schema_migrations")
        elif ledger_state == "missing_migrated":
            connection.execute("DROP TABLE schema_migrations")

    before = _history(database)
    with pytest.raises(PermissionError, match="valid resource authorship migration marker"):
        store.finish_run(
            run_id, result_digest="c" * 64,
            now=datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC),
        )
    assert _history(database) == before


def test_missing_registry_with_valid_v5_marker_denies_event_write_without_mutation(tmp_path):
    database, store, run_id = _database(tmp_path, "missing-registry")
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")
    before = _history(database)
    with pytest.raises(PermissionError, match="resource authorship registry"):
        store.finish_run(
            run_id, result_digest="d" * 64,
            now=datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC),
        )
    assert _history(database) == before


def test_pre_v5_ledger_with_workspace_schema_markers_denies_event_write_without_mutation(tmp_path):
    database, store, run_id = _database(tmp_path, "pre-v5-migrated")
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version >= 5")
        # Reuse the fixture's existing version-4 row after removing workspace migrations.

    before = _history(database)
    with pytest.raises(PermissionError, match="valid resource authorship migration marker"):
        store.finish_run(
            run_id, result_digest="e" * 64,
            now=datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC),
        )
    assert _history(database) == before


def test_missing_knowledge_table_with_workspace_identity_tables_denies_event_write_without_mutation(
    tmp_path,
):
    database, store, run_id = _database(tmp_path, "missing-knowledge")
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")
        connection.execute("DROP TABLE knowledge")
        connection.execute("DROP TABLE schema_migrations")

    before = _history(database)
    with pytest.raises(PermissionError, match="valid resource authorship migration marker"):
        store.finish_run(
            run_id, result_digest="f" * 64,
            now=datetime(2026, 1, 1, 0, 0, 2, tzinfo=UTC),
        )
    assert _history(database) == before
