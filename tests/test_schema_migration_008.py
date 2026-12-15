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
