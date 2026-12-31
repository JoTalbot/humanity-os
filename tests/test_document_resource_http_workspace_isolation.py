import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_detail_and_delete_routes_hide_foreign_workspace_resources(tmp_path):
    database = tmp_path / "document-resource-http-tenant-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace_id = "workspace:document-resource-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'document-resource-foreign', 'Document Resource Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:document-resource-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    documents = app.state.document_store
    owner_document = documents.create(
        "owner-private-detail.txt",
        "OWNER-DOCUMENT-DETAIL-PRIVATE-MARKER",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = documents.create(
        "foreign-private-detail.txt",
        "FOREIGN-DOCUMENT-DETAIL-PRIVATE-MARKER",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50944))
    client.cookies.set("humanity_session", session_token)
    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    }
    foreign_headers = {
        "X-Humanity-Workspace": foreign_workspace_id,
        "X-CSRF-Token": csrf_token,
    }

    owner_detail = client.get(
        f"/v1/documents/{owner_document['id']}", headers=owner_headers
    )
    assert owner_detail.status_code == 200, owner_detail.text
    assert owner_detail.json()["id"] == owner_document["id"]
    assert "OWNER-DOCUMENT-DETAIL-PRIVATE-MARKER" in owner_detail.text

    foreign_detail_from_owner = client.get(
        f"/v1/documents/{foreign_document['id']}", headers=owner_headers
    )
    missing_detail_from_owner = client.get(
        "/v1/documents/document:known-missing-detail", headers=owner_headers
    )
    assert foreign_detail_from_owner.status_code == 404
    assert foreign_detail_from_owner.json() == missing_detail_from_owner.json()
    assert foreign_document["id"] not in foreign_detail_from_owner.text
    assert "foreign-private-detail.txt" not in foreign_detail_from_owner.text
    assert "FOREIGN-DOCUMENT-DETAIL-PRIVATE-MARKER" not in foreign_detail_from_owner.text

    foreign_detail = client.get(
        f"/v1/documents/{foreign_document['id']}", headers=foreign_headers
    )
    assert foreign_detail.status_code == 200, foreign_detail.text
    assert foreign_detail.json()["id"] == foreign_document["id"]
    assert "FOREIGN-DOCUMENT-DETAIL-PRIVATE-MARKER" in foreign_detail.text
    assert owner_document["id"] not in foreign_detail.text
    assert "OWNER-DOCUMENT-DETAIL-PRIVATE-MARKER" not in foreign_detail.text

    denied_delete = client.delete(
        f"/v1/documents/{foreign_document['id']}", headers=owner_headers
    )
    missing_delete = client.delete(
        "/v1/documents/document:known-missing-delete", headers=owner_headers
    )
    assert denied_delete.status_code == 404
    assert denied_delete.json() == missing_delete.json()
    assert foreign_document["id"] not in denied_delete.text
    assert "foreign-private-detail.txt" not in denied_delete.text
    assert "FOREIGN-DOCUMENT-DETAIL-PRIVATE-MARKER" not in denied_delete.text

    # A denied cross-workspace mutation must leave the target intact and readable
    # only after explicitly selecting its owning workspace.
    preserved_foreign_detail = client.get(
        f"/v1/documents/{foreign_document['id']}", headers=foreign_headers
    )
    assert preserved_foreign_detail.status_code == 200, preserved_foreign_detail.text
    assert preserved_foreign_detail.json()["id"] == foreign_document["id"]

    allowed_delete = client.delete(
        f"/v1/documents/{foreign_document['id']}", headers=foreign_headers
    )
    assert allowed_delete.status_code == 204
    deleted_detail = client.get(
        f"/v1/documents/{foreign_document['id']}", headers=foreign_headers
    )
    assert deleted_detail.status_code == 404


def test_document_list_and_pagination_cursor_are_workspace_scoped(tmp_path):
    database = tmp_path / "document-list-http-workspace-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace_id = "workspace:document-list-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'document-list-foreign', 'Document List Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:document-list-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    documents = app.state.document_store
    owner_documents = [
        documents.create(
            f"owner-list-{index}.txt",
            f"OWNER-LIST-PRIVATE-MARKER-{index}",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        for index in range(2)
    ]
    foreign_documents = [
        documents.create(
            f"foreign-list-{index}.txt",
            f"FOREIGN-LIST-PRIVATE-MARKER-{index}",
            workspace_id=foreign_workspace_id,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        for index in range(2)
    ]

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50945))
    client.cookies.set("humanity_session", session_token)
    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    }
    foreign_headers = {
        "X-Humanity-Workspace": foreign_workspace_id,
        "X-CSRF-Token": csrf_token,
    }

    owner_page = client.get("/v1/documents?limit=100", headers=owner_headers)
    assert owner_page.status_code == 200, owner_page.text
    owner_items = owner_page.json()["items"]
    assert {item["id"] for item in owner_items} == {
        document["id"] for document in owner_documents
    }
    assert all("owner-list-" in item["filename"] for item in owner_items)
    assert all("foreign-list-" not in item["filename"] for item in owner_items)
    assert all(document["id"] not in owner_page.text for document in foreign_documents)
    assert "FOREIGN-LIST-PRIVATE-MARKER" not in owner_page.text

    foreign_page = client.get("/v1/documents?limit=100", headers=foreign_headers)
    assert foreign_page.status_code == 200, foreign_page.text
    foreign_items = foreign_page.json()["items"]
    assert {item["id"] for item in foreign_items} == {
        document["id"] for document in foreign_documents
    }
    assert all("foreign-list-" in item["filename"] for item in foreign_items)
    assert all("owner-list-" not in item["filename"] for item in foreign_items)
    assert all(document["id"] not in foreign_page.text for document in owner_documents)

    paginated_owner_page = client.get("/v1/documents?limit=1", headers=owner_headers)
    assert paginated_owner_page.status_code == 200, paginated_owner_page.text
    owner_cursor = paginated_owner_page.json()["next_cursor"]
    assert owner_cursor

    cursor_replay = client.get(
        "/v1/documents",
        params={"limit": 1, "cursor": owner_cursor},
        headers=foreign_headers,
    )
    assert cursor_replay.status_code == 422
    assert "Invalid document pagination cursor" in cursor_replay.text
    assert all(document["id"] not in cursor_replay.text for document in owner_documents)
    assert all(document["id"] not in cursor_replay.text for document in foreign_documents)
