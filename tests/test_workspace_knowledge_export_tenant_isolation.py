import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_knowledge_export_excludes_records_from_other_workspace(tmp_path):
    database = tmp_path / "knowledge-export-tenant-isolation.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50721))

    foreign_workspace_id = "workspace:knowledge-export-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'knowledge-export-foreign', 'Knowledge Export Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:knowledge-export-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    owner_record = KnowledgeRecord(
        kind="observation",
        title="Owner workspace export record",
        content="OWNER-WORKSPACE-EXPORT-CONTENT",
        visibility="shared",
    )
    foreign_record = KnowledgeRecord(
        kind="observation",
        title="Foreign workspace export record",
        content="FOREIGN-WORKSPACE-EXPORT-CONTENT-MUST-NOT-LEAK",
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

    response = client.get("/v1/knowledge/export")

    assert response.status_code == 200, response.text
    payload = response.json()
    exported_ids = {item["id"] for item in payload["items"]}
    assert owner_record.id in exported_ids
    assert foreign_record.id not in exported_ids
    assert "OWNER-WORKSPACE-EXPORT-CONTENT" in response.text
    assert "FOREIGN-WORKSPACE-EXPORT-CONTENT-MUST-NOT-LEAK" not in response.text
