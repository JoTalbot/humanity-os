import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_workspace_export_excludes_records_from_unselected_workspace(tmp_path):
    database = tmp_path / "workspace-export-tenant-isolation.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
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

    response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )

    assert response.status_code == 200, response.text
    assert owner_record.id in response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" in response.text
    assert foreign_record.id not in response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" not in response.text
