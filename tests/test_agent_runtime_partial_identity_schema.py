import sqlite3

import pytest

from humanity_os.agent_runtime import AgentRuntimeStore


@pytest.mark.parametrize(
    "identity_table",
    [
        "principals",
        "workspaces",
        "workspace_memberships",
        "service_identities",
        "principal_credentials",
        "workspace_capability_grants",
        "workspace_invitations",
        "resource_authorship",
    ],
)
def test_partial_identity_schema_without_migration_ledger_denies_run_start(
    tmp_path, identity_table
):
    database = tmp_path / f"partial-{identity_table}.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(f'CREATE TABLE "{identity_table}" (id TEXT PRIMARY KEY)')

    store = AgentRuntimeStore(database)
    with pytest.raises(
        PermissionError,
        match="valid resource authorship migration marker",
    ):
        store.start_run("researcher", "documents.search", "a" * 64)

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM agent_events").fetchone()[0] == 0


def test_pre_v5_ledger_without_identity_markers_keeps_legacy_bootstrap(tmp_path):
    database = tmp_path / "pre-v5.sqlite3"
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
