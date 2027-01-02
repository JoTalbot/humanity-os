import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_workspace_export_excludes_records_from_unselected_workspace(tmp_path):
    database = tmp_path / "workspace-export-tenant-isolation.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50722))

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

    # Use a real authenticated session: the test-only unauthenticated-local
    # mode intentionally pins requests to the owner workspace and ignores
    # workspace selection, which would make the reverse-direction assertion
    # exercise the wrong scope.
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

    # Documents and their indexed chunks are part of the aggregate workspace
    # export too; checking only knowledge rows would leave this resource family
    # outside the HTTP-level tenant-isolation assertion.
    owner_document = app.state.document_store.create(
        "owner-export-private-sentinel.txt",
        "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = app.state.document_store.create(
        "foreign-export-private-sentinel.txt",
        "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    owner_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )

    assert owner_response.status_code == 200, owner_response.text
    assert owner_record.id in owner_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" in owner_response.text
    assert foreign_record.id not in owner_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" not in owner_response.text
    assert owner_document["id"] in owner_response.text
    assert "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER" in owner_response.text
    assert foreign_document["id"] not in owner_response.text
    assert "foreign-export-private-sentinel.txt" not in owner_response.text
    assert "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK" not in owner_response.text

    foreign_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )

    assert foreign_response.status_code == 200, foreign_response.text
    assert foreign_record.id in foreign_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" in foreign_response.text
    assert owner_record.id not in foreign_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" not in foreign_response.text
    assert foreign_document["id"] in foreign_response.text
    assert "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK" in foreign_response.text
    assert owner_document["id"] not in foreign_response.text
    assert "owner-export-private-sentinel.txt" not in foreign_response.text
    assert "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER" not in foreign_response.text

    # A valid session must not turn an arbitrary workspace header into an
    # export capability. Unknown selections fail closed without disclosing
    # either workspace's records or document metadata.
    unknown_workspace_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": "workspace:workspace-export-unknown"},
    )

    assert unknown_workspace_response.status_code == 403
    assert owner_record.id not in unknown_workspace_response.text
    assert foreign_record.id not in unknown_workspace_response.text
    assert owner_document["id"] not in unknown_workspace_response.text
    assert foreign_document["id"] not in unknown_workspace_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" not in unknown_workspace_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" not in unknown_workspace_response.text
    assert "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER" not in unknown_workspace_response.text
    assert "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK" not in unknown_workspace_response.text
