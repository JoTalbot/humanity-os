import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_answer_context_citations_are_isolated_over_authenticated_http(tmp_path):
    database = tmp_path / "answer-context-workspace-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:answer-context-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'answer-context-foreign', 'Answer Context Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-31T00:00:00+00:00')""",
            (
                "membership:answer-context-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
            ),
        )

    documents = app.state.document_store
    owner_document = documents.create(
        "owner-context-sentinel.txt",
        "shared answer-context phrase OWNER-CONTEXT-PRIVATE-MARKER",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = documents.create(
        "foreign-context-sentinel.txt",
        "shared answer-context phrase FOREIGN-CONTEXT-PRIVATE-MARKER",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50731))
    client.cookies.set("humanity_session", session_token)
    csrf_headers = {"X-CSRF-Token": csrf_token}

    owner_response = client.post(
        "/v1/answers/context",
        json={"query": "shared answer-context phrase"},
        headers={**csrf_headers, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_response.status_code == 200, owner_response.text
    owner_payload = owner_response.json()
    owner_sources = owner_payload["sources"]
    assert [source["document_id"] for source in owner_sources] == [owner_document["id"]]
    assert owner_payload["manifest_sha256"]
    assert "OWNER-CONTEXT-PRIVATE-MARKER" in owner_response.text
    assert "FOREIGN-CONTEXT-PRIVATE-MARKER" not in owner_response.text
    assert foreign_document["id"] not in owner_response.text
    assert "foreign-context-sentinel.txt" not in owner_response.text

    foreign_response = client.post(
        "/v1/answers/context",
        json={"query": "shared answer-context phrase"},
        headers={**csrf_headers, "X-Humanity-Workspace": foreign_workspace},
    )
    assert foreign_response.status_code == 200, foreign_response.text
    foreign_payload = foreign_response.json()
    assert [source["document_id"] for source in foreign_payload["sources"]] == [
        foreign_document["id"]
    ]
    assert "FOREIGN-CONTEXT-PRIVATE-MARKER" in foreign_response.text
    assert "OWNER-CONTEXT-PRIVATE-MARKER" not in foreign_response.text
    assert owner_document["id"] not in foreign_response.text
    assert "owner-context-sentinel.txt" not in foreign_response.text
