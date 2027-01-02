"""Agent knowledge search must inherit the initiating human's workspace membership."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_researcher_knowledge_search_denies_workspace_without_membership_before_audit(
    tmp_path,
):
    database = tmp_path / "agent-knowledge-search-membership.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50943))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Owner-only search marker",
            "content": "private owner knowledge must not cross workspace boundaries",
            "visibility": "private",
        },
    )
    assert created.status_code == 201, created.text
    record_id = created.json()["id"]

    own_result = app.state.agent_runtime.invoke(
        "researcher",
        "knowledge.search",
        {"query": "owner-only search marker"},
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert any(item["id"] == record_id for item in own_result["result"])

    foreign_workspace_id = "workspace:agent-knowledge-search-no-member"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (
                   ?, 'agent-knowledge-search-no-member',
                   'Agent knowledge search no-member target',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        assert connection.execute(
            """SELECT 1 FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ? AND status = 'active'""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        ).fetchone() is None
        protected_tables = (
            "agent_runs",
            "agent_events",
            "resource_authorship",
        )
        before = {
            table: connection.execute(
                f"SELECT * FROM {table} ORDER BY rowid"
            ).fetchall()
            for table in protected_tables
        }

    with pytest.raises(PermissionError, match="active workspace membership"):
        app.state.agent_runtime.invoke(
            "researcher",
            "knowledge.search",
            {"query": "owner-only search marker"},
            workspace_id=foreign_workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        after = {
            table: connection.execute(
                f"SELECT * FROM {table} ORDER BY rowid"
            ).fetchall()
            for table in protected_tables
        }

    assert after == before
