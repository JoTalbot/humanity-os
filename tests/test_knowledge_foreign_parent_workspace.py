import sqlite3

from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


class TestClient(_TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)
        token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
        self.cookies.set("humanity_session", token)
        self.headers.update({
            "X-CSRF-Token": csrf,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        })


def test_known_foreign_knowledge_parent_cannot_expose_or_mutate_revision_history(tmp_path):
    database = tmp_path / "foreign-knowledge-parent.sqlite3"
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    foreign_workspace = "workspace:foreign-knowledge-revision-parent"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'foreign-knowledge-revision-parent',
                         'Foreign knowledge workspace', 'personal', 'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-17T00:00:00+00:00"),
        )

    owner_response = client.post(
        "/v1/knowledge",
        json={"kind": "claim", "title": "Owner record", "content": "Owner content"},
    )
    assert owner_response.status_code == 201
    owner_record = KnowledgeRecord.model_validate(owner_response.json())
    foreign_record_id = "foreign-known-knowledge-record"
    foreign_record = owner_record.model_copy(
        update={
            "id": foreign_record_id,
            "title": "Foreign record",
            "content": "Must remain in its original workspace",
        }
    )
    store = KnowledgeStore(database)
    store.create(
        foreign_record,
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        before = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("knowledge", "knowledge_revisions", "resource_authorship")
        }

    assert client.get(f"/v1/knowledge/{foreign_record_id}").status_code == 404
    assert client.get(
        f"/v1/knowledge/{foreign_record_id}/revisions"
    ).status_code == 404
    assert client.put(
        f"/v1/knowledge/{foreign_record_id}",
        json={
            "kind": "claim",
            "title": "Unauthorized replacement",
            "content": "This write must not happen",
        },
    ).status_code == 404
    assert client.delete(f"/v1/knowledge/{foreign_record_id}").status_code == 404

    with sqlite3.connect(database) as connection:
        after = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("knowledge", "knowledge_revisions", "resource_authorship")
        }

    assert after == before
    assert store.get(
        foreign_record_id,
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ).content == "Must remain in its original workspace"
    assert client.get(f"/v1/knowledge/{owner_record.id}").status_code == 200
    assert client.get(
        f"/v1/knowledge/{owner_record.id}/revisions"
    ).status_code == 200
