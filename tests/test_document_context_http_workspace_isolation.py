import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_context_http_results_are_isolated_by_selected_workspace(tmp_path):
    database = tmp_path / "document-context-http-workspace-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace_id = "workspace:document-context-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'document-context-foreign', 'Document Context Foreign',
                         'shared', 'workspace', ?, '2027-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:document-context-foreign-owner', ?, ?, 'owner',
                   'active', '2027-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        # Keep a second active human owner so the last-owner invariant does
        # not prevent this test from exercising membership suspension.
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:document-context-foreign-backup-owner',
                   'human', 'Foreign Backup Owner', 'active',
                   '2027-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:document-context-foreign-backup-owner', ?,
                   'principal:document-context-foreign-backup-owner', 'owner',
                   'active', '2027-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id,),
        )

    documents = app.state.document_store
    owner_document = documents.create(
        "owner-context-sentinel.txt",
        "shared context evidence OWNER-CONTEXT-PRIVATE-MARKER",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = documents.create(
        "foreign-context-sentinel.txt",
        "shared context evidence FOREIGN-CONTEXT-PRIVATE-MARKER",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50943))
    client.cookies.set("humanity_session", session_token)
    csrf_headers = {"X-CSRF-Token": csrf_token}
    payload = {"query": "shared context evidence", "passage_limit": 5, "max_context_chars": 1024}

    owner_response = client.post(
        "/v1/documents/context",
        json=payload,
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        },
    )
    assert owner_response.status_code == 200, owner_response.text
    owner_packet = owner_response.json()
    assert [item["document_id"] for item in owner_packet["passages"]] == [
        owner_document["id"]
    ]
    assert "OWNER-CONTEXT-PRIVATE-MARKER" in owner_packet["context"]
    assert "FOREIGN-CONTEXT-PRIVATE-MARKER" not in owner_response.text
    assert foreign_document["id"] not in owner_response.text
    assert "foreign-context-sentinel.txt" not in owner_response.text
    assert owner_packet["processing"]["model_called"] is False
    assert owner_packet["processing"]["external_processing"] is False

    foreign_response = client.post(
        "/v1/documents/context",
        json=payload,
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": foreign_workspace_id,
        },
    )
    assert foreign_response.status_code == 200, foreign_response.text
    foreign_packet = foreign_response.json()
    assert [item["document_id"] for item in foreign_packet["passages"]] == [
        foreign_document["id"]
    ]
    assert "FOREIGN-CONTEXT-PRIVATE-MARKER" in foreign_packet["context"]
    assert "OWNER-CONTEXT-PRIVATE-MARKER" not in foreign_response.text
    assert owner_document["id"] not in foreign_response.text
    assert "owner-context-sentinel.txt" not in foreign_response.text

    # Membership changes must be observed on the next request even when the
    # principal's cookie-backed session remains valid.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships
               SET status = 'suspended'
               WHERE id = 'membership:document-context-foreign-owner'"""
        )

    suspended_membership = client.post(
        "/v1/documents/context",
        json={
            "query": "FOREIGN-CONTEXT-PRIVATE-MARKER",
            "passage_limit": 5,
            "max_context_chars": 1024,
        },
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": foreign_workspace_id,
        },
    )
    assert suspended_membership.status_code == 403
    assert "FOREIGN-CONTEXT-PRIVATE-MARKER" not in suspended_membership.text
    assert foreign_document["id"] not in suspended_membership.text
    assert "foreign-context-sentinel.txt" not in suspended_membership.text

    foreign_term_from_owner = client.post(
        "/v1/documents/context",
        json={
            "query": "FOREIGN-CONTEXT-PRIVATE-MARKER",
            "passage_limit": 5,
            "max_context_chars": 1024,
        },
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        },
    )
    assert foreign_term_from_owner.status_code == 200
    assert foreign_term_from_owner.json()["passages"] == []
    assert foreign_term_from_owner.json()["context"] == ""
    assert foreign_document["id"] not in foreign_term_from_owner.text
    assert "foreign-context-sentinel.txt" not in foreign_term_from_owner.text

    unknown_workspace = client.post(
        "/v1/documents/context",
        json={
            "query": "FOREIGN-CONTEXT-PRIVATE-MARKER",
            "passage_limit": 5,
            "max_context_chars": 1024,
        },
        headers={
            **csrf_headers,
            "X-Humanity-Workspace": "workspace:document-context-unknown",
        },
    )
    assert unknown_workspace.status_code == 403
    assert "FOREIGN-CONTEXT-PRIVATE-MARKER" not in unknown_workspace.text
    assert foreign_document["id"] not in unknown_workspace.text
