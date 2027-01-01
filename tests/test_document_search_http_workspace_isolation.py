import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_search_http_results_are_isolated_by_selected_workspace(tmp_path):
    database = tmp_path / "document-search-http-workspace-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace_id = "workspace:document-search-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'document-search-foreign', 'Document Search Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:document-search-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    documents = app.state.document_store
    owner_document = documents.create(
        "owner-search-sentinel.txt",
        "shared tenant-search phrase OWNER-SEARCH-PRIVATE-MARKER",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = documents.create(
        "foreign-search-sentinel.txt",
        "shared tenant-search phrase FOREIGN-SEARCH-PRIVATE-MARKER",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50942))
    client.cookies.set("humanity_session", session_token)
    csrf_headers = {"X-CSRF-Token": csrf_token}

    owner_response = client.post(
        "/v1/documents/search",
        json={"query": "shared tenant-search phrase"},
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        },
    )
    assert owner_response.status_code == 200, owner_response.text
    owner_payload = owner_response.json()
    assert [item["document_id"] for item in owner_payload["items"]] == [owner_document["id"]]
    assert "OWNER-SEARCH-PRIVATE-MARKER" in owner_response.text
    assert "FOREIGN-SEARCH-PRIVATE-MARKER" not in owner_response.text
    assert foreign_document["id"] not in owner_response.text
    assert "foreign-search-sentinel.txt" not in owner_response.text

    foreign_response = client.post(
        "/v1/documents/search",
        json={"query": "shared tenant-search phrase"},
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": foreign_workspace_id,
        },
    )
    assert foreign_response.status_code == 200, foreign_response.text
    foreign_payload = foreign_response.json()
    assert [item["document_id"] for item in foreign_payload["items"]] == [
        foreign_document["id"]
    ]
    assert "FOREIGN-SEARCH-PRIVATE-MARKER" in foreign_response.text
    assert "OWNER-SEARCH-PRIVATE-MARKER" not in foreign_response.text
    assert owner_document["id"] not in foreign_response.text
    assert "owner-search-sentinel.txt" not in foreign_response.text

    foreign_term_from_owner = client.post(
        "/v1/documents/search",
        json={"query": "FOREIGN-SEARCH-PRIVATE-MARKER"},
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        },
    )
    assert foreign_term_from_owner.status_code == 200
    assert foreign_term_from_owner.json() == {"items": []}
    assert foreign_document["id"] not in foreign_term_from_owner.text
    assert "foreign-search-sentinel.txt" not in foreign_term_from_owner.text

    unknown_workspace = client.post(
        "/v1/documents/search",
        json={"query": "FOREIGN-SEARCH-PRIVATE-MARKER"},
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": "workspace:document-search-unknown",
        },
    )
    assert unknown_workspace.status_code == 403
    assert "FOREIGN-SEARCH-PRIVATE-MARKER" not in unknown_workspace.text
    assert foreign_document["id"] not in unknown_workspace.text
