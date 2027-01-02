import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_context_search_does_not_reveal_foreign_workspace_matches(tmp_path):
    database = tmp_path / "document-context-http-non-oracle.sqlite3"
    app = create_app(str(database))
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
               ) VALUES (
                   'membership:document-context-foreign', ?, ?, 'owner',
                   'active', '2027-01-02T00:00:00+00:00'
               )""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    secret_query = "quartz orchid"
    secret_content = (
        "Private foreign workspace document contains quartz orchid "
        "and must never appear in the owner's context."
    )
    foreign_document = app.state.document_store.create(
        "foreign-context-secret.txt",
        secret_content,
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50973))
    session_token, _csrf_token = app.state.auth_store.create_session(
        OWNER_PRINCIPAL_ID
    )
    client.cookies.set("humanity_session", session_token)

    def context(query, workspace_id):
        return client.post(
            "/v1/documents/context",
            json={"query": query, "passage_limit": 5, "max_context_chars": 4096},
            headers={
                "X-Humanity-Workspace": workspace_id,
                "X-CSRF-Token": _csrf_token,
            },
        )

    # The same query finds the document only in its owning workspace.
    foreign_context = context(secret_query, foreign_workspace)
    assert foreign_context.status_code == 200, foreign_context.text
    assert foreign_document["id"] in foreign_context.text
    assert secret_content in foreign_context.text

    # A known foreign match must be indistinguishable from a query with no
    # matching document in the selected workspace.
    foreign_replay = context(secret_query, OWNER_WORKSPACE_ID)
    missing_query = context("celadon velvet", OWNER_WORKSPACE_ID)
    assert foreign_replay.status_code == missing_query.status_code == 200
    foreign_result = foreign_replay.json()
    missing_result = missing_query.json()
    # The API echoes the caller-supplied query; compare all retrieval outcomes
    # while excluding that expected, request-controlled field.
    assert foreign_result.pop("query") == secret_query
    assert missing_result.pop("query") == "celadon velvet"
    assert foreign_result == missing_result
    assert foreign_document["id"] not in foreign_replay.text
    assert "foreign-context-secret.txt" not in foreign_replay.text
    assert secret_content not in foreign_replay.text

    # An unknown workspace is rejected without turning the query into an
    # existence oracle or disclosing any foreign resource metadata.
    unknown_workspace = context(secret_query, "workspace:document-context-unknown")
    assert unknown_workspace.status_code == 403
    assert foreign_document["id"] not in unknown_workspace.text
    assert "foreign-context-secret.txt" not in unknown_workspace.text
    assert secret_content not in unknown_workspace.text
