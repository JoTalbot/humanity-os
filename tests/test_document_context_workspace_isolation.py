"""HTTP regression coverage for generated document context across workspaces."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_context_does_not_retrieve_foreign_workspace_sources(tmp_path):
    database = tmp_path / "document-context-workspace-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:document-context-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'document-context-foreign', 'Document Context Foreign',
                         'shared', 'workspace', ?, '2027-01-02T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:document-context-foreign', ?, ?, 'owner',
                         'active', '2027-01-02T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    foreign_marker = "FOREIGN-COBALT-CONTEXT-ONLY-MARKER"
    foreign_document = store.create(
        "foreign-context.txt",
        f"Confidential source contains {foreign_marker}.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    owner_document = store.create(
        "owner-context.txt",
        "The owner workspace contains unrelated local notes.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50944))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    payload = {
        "query": "cobalt context only marker",
        "passage_limit": 5,
        "max_context_chars": 2048,
    }

    owner_context = client.post(
        "/v1/documents/context",
        json=payload,
        headers={
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
            "X-CSRF-Token": csrf_token,
        },
    )
    assert owner_context.status_code == 200, owner_context.text
    assert owner_context.json()["passages"] == []
    assert owner_context.json()["context"] == ""
    assert foreign_document["id"] not in owner_context.text
    assert foreign_marker not in owner_context.text

    foreign_context = client.post(
        "/v1/documents/context",
        json=payload,
        headers={
            "X-Humanity-Workspace": foreign_workspace,
            "X-CSRF-Token": csrf_token,
        },
    )
    assert foreign_context.status_code == 200, foreign_context.text
    passages = foreign_context.json()["passages"]
    assert [item["document_id"] for item in passages] == [foreign_document["id"]]
    assert foreign_marker in foreign_context.json()["context"]
    assert owner_document["id"] not in foreign_context.text
