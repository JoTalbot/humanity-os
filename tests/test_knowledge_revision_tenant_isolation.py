import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_knowledge_revision_history_is_scoped_to_selected_workspace(tmp_path):
    database = tmp_path / "knowledge-revision-tenant-isolation.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("a long secure test password")
    client = TestClient(app, client=("127.0.0.1", 50723))

    login = client.post(
        "/auth/login", json={"password": "a long secure test password"}
    )
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]
    write_headers = {"X-CSRF-Token": csrf}

    foreign_workspace_id = "workspace:revision-history-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'revision-history-foreign', 'Revision History Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:revision-history-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    def create_and_revise(workspace_id, slug, marker):
        headers = {
            **write_headers,
            "X-Humanity-Workspace": workspace_id,
        }
        created = client.post(
            "/v1/knowledge",
            headers=headers,
            json={
                "kind": "observation",
                "title": f"{slug} original",
                "content": f"{marker} original content",
            },
        )
        assert created.status_code == 201, created.text
        record = created.json()
        updated = client.put(
            f"/v1/knowledge/{record['id']}",
            headers=headers,
            json={
                "kind": "observation",
                "title": f"{slug} revised",
                "content": f"{marker} revised content",
            },
        )
        assert updated.status_code == 200, updated.text
        return record["id"]

    owner_record_id = create_and_revise(
        OWNER_WORKSPACE_ID, "owner-workspace", "OWNER-REVISION-PRIVATE-MARKER"
    )
    foreign_record_id = create_and_revise(
        foreign_workspace_id, "foreign-workspace", "FOREIGN-REVISION-MUST-NOT-LEAK"
    )

    owner_history = client.get(
        f"/v1/knowledge/{owner_record_id}/revisions",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_history.status_code == 200, owner_history.text
    assert len(owner_history.json()) == 2
    assert all(item["record_id"] == owner_record_id for item in owner_history.json())
    assert "OWNER-REVISION-PRIVATE-MARKER" in owner_history.text
    assert foreign_record_id not in owner_history.text
    assert "FOREIGN-REVISION-MUST-NOT-LEAK" not in owner_history.text

    foreign_history_from_owner = client.get(
        f"/v1/knowledge/{foreign_record_id}/revisions",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    missing_history_from_owner = client.get(
        "/v1/knowledge/knowledge:known-missing-revision-history/revisions",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert foreign_history_from_owner.status_code == 404
    assert missing_history_from_owner.status_code == 404
    # A known foreign record must be indistinguishable from an unknown ID.
    assert foreign_history_from_owner.json() == missing_history_from_owner.json()
    assert "FOREIGN-REVISION-MUST-NOT-LEAK" not in foreign_history_from_owner.text
    assert foreign_record_id not in foreign_history_from_owner.text

    foreign_history = client.get(
        f"/v1/knowledge/{foreign_record_id}/revisions",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )
    assert foreign_history.status_code == 200, foreign_history.text
    assert len(foreign_history.json()) == 2
    assert all(
        item["record_id"] == foreign_record_id for item in foreign_history.json()
    )
