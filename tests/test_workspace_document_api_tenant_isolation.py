"""HTTP-level cross-tenant document ID and search isolation regressions."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


FOREIGN_PRINCIPAL = "principal:document-api-foreign"
FOREIGN_WORKSPACE = "workspace:document-api-foreign"
SECRET = "foreign-workspace-document-secret-marker"
CREATED_AT = "2026-12-30T00:00:00+00:00"


def test_document_ids_and_search_cannot_cross_workspace_api_boundary(tmp_path):
    database = tmp_path / "document-api-tenant-isolation.sqlite3"
    app = create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Foreign workspace owner', 'active', ?)""",
            (FOREIGN_PRINCIPAL, CREATED_AT),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'document-api-foreign', 'Foreign workspace',
                         'shared', 'workspace', ?, ?)""",
            (FOREIGN_WORKSPACE, FOREIGN_PRINCIPAL, CREATED_AT),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:document-api-foreign",
                FOREIGN_WORKSPACE,
                FOREIGN_PRINCIPAL,
                CREATED_AT,
            ),
        )

    document = app.state.document_store.create(
        "owner-private-notes.txt",
        f"Private document body {SECRET}",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(FOREIGN_PRINCIPAL)
    client.cookies.set("humanity_session", token)
    workspace_headers = {"X-Humanity-Workspace": FOREIGN_WORKSPACE}

    # A real foreign resource ID must be indistinguishable from a missing ID.
    denied_read = client.get(
        f"/v1/documents/{document['id']}", headers=workspace_headers
    )
    assert denied_read.status_code == 404
    assert SECRET not in denied_read.text

    # Search terms must not reveal that the foreign document exists.
    search = client.post(
        "/v1/documents/search",
        json={"query": SECRET},
        headers={**workspace_headers, "X-CSRF-Token": csrf},
    )
    assert search.status_code == 200, search.text
    assert SECRET not in search.text
    assert search.json()["items"] == []

    # A foreign ID cannot be used as a deletion oracle or mutate the source.
    denied_delete = client.delete(
        f"/v1/documents/{document['id']}",
        headers={**workspace_headers, "X-CSRF-Token": csrf},
    )
    assert denied_delete.status_code == 404
    assert app.state.document_store.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None

    # The owning workspace still sees the same resource, proving the denial
    # above was scoped rather than caused by a missing or invalid fixture.
    owner_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", owner_token)
    owner_read = client.get(
        f"/v1/documents/{document['id']}",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_read.status_code == 200, owner_read.text
    assert SECRET in owner_read.text

    # A pagination cursor is scoped to both the workspace and principal that
    # issued it. Replaying an owner cursor in the foreign workspace must fail
    # closed instead of exposing any owner document metadata.
    app.state.document_store.create(
        "owner-pagination-extra.txt",
        "Second owner-only document for cursor coverage",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    owner_page = client.get(
        "/v1/documents?limit=1",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_page.status_code == 200, owner_page.text
    owner_cursor = owner_page.json()["next_cursor"]
    assert owner_cursor

    client.cookies.set("humanity_session", token)
    replayed_cursor = client.get(
        "/v1/documents",
        params={"limit": 1, "cursor": owner_cursor},
        headers=workspace_headers,
    )
    assert replayed_cursor.status_code == 422, replayed_cursor.text
    assert document["id"] not in replayed_cursor.text
    assert SECRET not in replayed_cursor.text

