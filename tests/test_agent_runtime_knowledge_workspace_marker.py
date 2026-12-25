import sqlite3

import pytest

from humanity_os.agent_runtime import AgentRuntimeStore


@pytest.mark.parametrize("ledger_state", ["missing", "empty", "pre_v5"])
def test_knowledge_workspace_column_marks_damaged_workspace_schema(
    tmp_path, ledger_state
):
    database = tmp_path / f"damaged-{ledger_state}.sqlite3"
    store = AgentRuntimeStore(database)

    with sqlite3.connect(database) as connection:
        # Model the partial-damage case: the identity tables are gone, but the
        # durable workspace marker added to the knowledge table survives.
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                workspace_id TEXT NOT NULL
            )"""
        )
        if ledger_state != "missing":
            connection.execute(
                """CREATE TABLE schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )"""
            )
        if ledger_state == "pre_v5":
            connection.execute(
                """INSERT INTO schema_migrations(version, name, applied_at)
                   VALUES (4, 'legacy_pre_workspace', '2026-01-01T00:00:00+00:00')"""
            )

    with pytest.raises(
        PermissionError,
        match="valid resource authorship migration marker",
    ):
        store.start_run("researcher", "documents.search", "a" * 64)

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM agent_events").fetchone()[0] == 0


def test_pre_v5_legacy_runtime_without_workspace_markers_keeps_bootstrap(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    store = AgentRuntimeStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO schema_migrations(version, name, applied_at)
               VALUES (4, 'legacy_pre_workspace', '2026-01-01T00:00:00+00:00')"""
        )

    run_id = store.start_run("researcher", "documents.search", "b" * 64)
    assert run_id
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM agent_events").fetchone()[0] == 1
