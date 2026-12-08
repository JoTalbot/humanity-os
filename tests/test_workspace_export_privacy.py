import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def _add_second_member(database):
    principal_id = "principal:workspace-export-private-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private Author', 'active', '2026-12-09T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:workspace-export-private-author', ?, ?, 'editor',
                   'active', '2026-12-09T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID, principal_id),
        )
    return principal_id


def _create_private_record(store, principal_id):
    record = KnowledgeRecord(
        kind="claim",
        title="Author-only export marker",
        content="PRIVATE-EXPORT-CONTENT-MUST-NOT-LEAK",
        visibility="private",
    )
    store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=principal_id,
    )
    return record


def test_workspace_export_denies_owner_when_another_member_has_private_records(tmp_path):
    database = tmp_path / "workspace-export-private-owner.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50700))
    second_author = _add_second_member(database)
    _create_private_record(app.state.knowledge_store, second_author)

    response = client.get("/v1/workspace/export")

    assert response.status_code == 403
    assert "PRIVATE-EXPORT-CONTENT-MUST-NOT-LEAK" not in response.text


def test_workspace_export_allows_private_records_to_their_author(tmp_path):
    database = tmp_path / "workspace-export-private-author.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    second_author = _add_second_member(database)
    record = _create_private_record(app.state.knowledge_store, second_author)

    exported = KnowledgeStore(database).export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=second_author,
    )

    exported_ids = {row["id"] for row in exported["tables"]["knowledge"]}
    assert record.id in exported_ids
