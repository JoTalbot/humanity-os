import sqlite3

from humanity_os.schema import _migration_008_immutable_resource_workspace_ownership


def test_immutable_workspace_migration_waits_for_all_domain_tables():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        "CREATE TABLE knowledge (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL)"
    )

    assert _migration_008_immutable_resource_workspace_ownership(connection) is False
    triggers = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger'"
    ).fetchall()
    assert triggers == []


def test_immutable_workspace_migration_creates_no_partial_triggers():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    tables = (
        "knowledge", "knowledge_revisions", "decisions", "knowledge_conflicts",
        "evidence_assessments", "documents", "document_chunks", "document_sources",
        "memory_proposals", "memory_items", "memory_events", "agent_runs",
        "agent_events", "claims", "claim_relations", "claim_assessments",
        "reasoning_runs", "auth_audit_events",
    )
    for table in tables:
        workspace_column = "" if table == "auth_audit_events" else ", workspace_id TEXT"
        connection.execute(
            f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY{workspace_column})'
        )

    assert _migration_008_immutable_resource_workspace_ownership(connection) is False
    triggers = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger'"
    ).fetchall()
    assert triggers == []


def test_immutable_workspace_migration_installs_guards_for_every_domain_table():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    tables = (
        "knowledge", "knowledge_revisions", "decisions", "knowledge_conflicts",
        "evidence_assessments", "documents", "document_chunks", "document_sources",
        "memory_proposals", "memory_items", "memory_events", "agent_runs",
        "agent_events", "claims", "claim_relations", "claim_assessments",
        "reasoning_runs", "auth_audit_events",
    )
    for table in tables:
        connection.execute(
            f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL)'
        )
        connection.execute(
            f'INSERT INTO "{table}" (id, workspace_id) VALUES (?, ?)',
            (f"{table}:row", "workspace:original"),
        )

    assert _migration_008_immutable_resource_workspace_ownership(connection) is None

    trigger_names = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        )
    }
    assert trigger_names == {
        f"prevent_{table}_workspace_reassignment" for table in tables
    }

    for table in tables:
        try:
            connection.execute(
                f'UPDATE "{table}" SET workspace_id = ? WHERE id = ?',
                ("workspace:other", f"{table}:row"),
            )
        except sqlite3.IntegrityError as exc:
            assert "resource workspace ownership is immutable" in str(exc)
        else:
            raise AssertionError(f"{table} allowed workspace ownership reassignment")

        assert connection.execute(
            f'SELECT workspace_id FROM "{table}" WHERE id = ?',
            (f"{table}:row",),
        ).fetchone()["workspace_id"] == "workspace:original"
