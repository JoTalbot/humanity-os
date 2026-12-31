import sqlite3

from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_workspace_export_excludes_records_from_unselected_workspace(tmp_path):
    database = tmp_path / "workspace-export-tenant-isolation.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50722))

    def workspace_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
        }

    app.add_api_route("/test/workspace-context", workspace_context)

    foreign_workspace_id = "workspace:workspace-export-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'workspace-export-foreign', 'Workspace Export Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:workspace-export-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    # Use a real authenticated session: unauthenticated-local mode pins requests
    # to the owner workspace and ignores the workspace-selection header.
    session_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_record = KnowledgeRecord(
        kind="observation",
        title="Owner workspace full export record",
        content="OWNER-WORKSPACE-FULL-EXPORT-CONTENT",
        visibility="shared",
    )
    foreign_record = KnowledgeRecord(
        kind="observation",
        title="Foreign workspace full export record",
        content="FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK",
        visibility="shared",
    )
    app.state.knowledge_store.create(
        owner_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    app.state.knowledge_store.create(
        foreign_record,
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert app.state.auth_store.resolve_session_principal(session_token) == OWNER_PRINCIPAL_ID
    assert (
        app.state.workspace_authorizer.resolve_workspace(
            OWNER_PRINCIPAL_ID, foreign_workspace_id
        ).workspace_id
        == foreign_workspace_id
    )
    direct_foreign_export = app.state.knowledge_store.export_workspace(
        foreign_workspace_id, principal_id=OWNER_PRINCIPAL_ID
    )
    assert any(
        row["id"] == foreign_record.id
        for row in direct_foreign_export["tables"]["knowledge"]
    )

    owner_context = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_context.status_code == 200, owner_context.text
    assert owner_context.json() == {
        "principal_id": OWNER_PRINCIPAL_ID,
        "workspace_id": OWNER_WORKSPACE_ID,
    }

    owner_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )

    assert owner_response.status_code == 200, owner_response.text
    assert owner_record.id in owner_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" in owner_response.text
    assert foreign_record.id not in owner_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" not in owner_response.text

    foreign_context = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )
    assert foreign_context.status_code == 200, foreign_context.text
    assert foreign_context.json() == {
        "principal_id": OWNER_PRINCIPAL_ID,
        "workspace_id": foreign_workspace_id,
    }

    foreign_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )

    assert foreign_response.status_code == 200, foreign_response.text
    assert foreign_record.id in foreign_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" in foreign_response.text
    assert owner_record.id not in foreign_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" not in foreign_response.text
