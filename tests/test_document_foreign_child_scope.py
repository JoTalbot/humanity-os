import sqlite3

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_foreign_document_parent_and_known_child_ids_are_side_effect_free(tmp_path):
    database = tmp_path / "foreign-document-child.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:foreign-document-child"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign-document-child', 'Foreign document child',
                         'shared', 'workspace', ?, '2026-12-09T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:foreign-document-child', ?, ?, 'owner',
                         'active', '2026-12-09T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    document = store.create(
        "foreign-parent.txt",
        "A child chunk must remain inaccessible through a foreign parent scope.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    document_id = document["id"]
    chunk_id = document["chunks"][0]["id"]

    # Possession of a valid child identifier must not bypass the parent scope.
    assert store.get_source_chunk(
        document_id, chunk_id, workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert store.get_source_chunk(
        document_id, chunk_id, workspace_id=None
    ) is None
    assert store.get_source_chunk(
        document_id, chunk_id, workspace_id="workspace:unknown"
    ) is None
    assert store.get(document_id, workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.delete(
        document_id,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    ) is False

    # Rejected reads/deletes must not detach or mutate the actual child.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM documents WHERE id = ? AND workspace_id = ?",
            (document_id, foreign_workspace),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM document_chunks WHERE id = ? AND document_id = ?",
            (chunk_id, document_id),
        ).fetchone()[0] == 1

    assert store.get_source_chunk(
        document_id, chunk_id, workspace_id=foreign_workspace
    ) is not None
    assert store.get(document_id, workspace_id=foreign_workspace) is not None



def test_foreign_document_and_original_source_routes_hide_known_ids(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from humanity_os import documents as document_module
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    database = tmp_path / "foreign-document-routes.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:foreign-document-routes"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign-document-routes', 'Foreign document routes',
                         'shared', 'workspace', ?, '2026-12-15T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:foreign-document-routes', ?, ?, 'owner',
                         'active', '2026-12-15T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    source_bytes = b"foreign binary source"
    parsed_text = "Known foreign document source must not be disclosed."
    monkeypatch.setattr(
        document_module,
        "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=parsed_text,
            source_sha256=__import__("hashlib").sha256(data).hexdigest(),
            parser="test-parser",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[{
                "kind": "pdf_page",
                "page": 1,
                "start_offset": 0,
                "end_offset": len(parsed_text),
            }],
        ),
    )
    foreign_document = store.create_binary(
        "foreign.pdf",
        source_bytes,
        "application/pdf",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}

    # Known document and original-source IDs must not cross the selected workspace.
    assert client.get(
        f"/v1/documents/{foreign_document['id']}", headers=headers
    ).status_code == 404
    foreign_source_response = client.get(
        f"/v1/documents/{foreign_document['id']}/source", headers=headers
    )
    missing_source_response = client.get(
        "/v1/documents/nonexistent-document/source", headers=headers
    )
    assert foreign_source_response.status_code == 404
    # A caller who knows a foreign document ID must not gain a source-existence
    # oracle: the response is byte-identical to the response for an absent ID.
    assert foreign_source_response.content == missing_source_response.content
    assert foreign_document["id"] not in foreign_source_response.text
    assert "foreign.pdf" not in foreign_source_response.text
    assert parsed_text not in foreign_source_response.text
    assert source_bytes not in foreign_source_response.content
    assert foreign_source_response.headers.get("cache-control") == "no-store"
    assert client.delete(
        f"/v1/documents/{foreign_document['id']}",
        headers={**headers, "X-CSRF-Token": csrf},
    ).status_code == 404

    # Selecting the owning workspace restores the original source response;
    # authorization is based on the request's workspace, not a global owner.
    own_source_response = client.get(
        f"/v1/documents/{foreign_document['id']}/source",
        headers={"X-Humanity-Workspace": foreign_workspace},
    )
    assert own_source_response.status_code == 200
    assert own_source_response.content == source_bytes
    assert own_source_response.headers["content-type"] == "application/pdf"
    assert "filename*=UTF-8''foreign.pdf" in own_source_response.headers["content-disposition"]
    assert own_source_response.headers["cache-control"] == "no-store"
    assert own_source_response.headers["x-content-type-options"] == "nosniff"

    # The same records remain intact and readable in their owning workspace.
    assert store.get(
        foreign_document["id"], workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert store.get_source_file(
        foreign_document["id"], workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["content"] == source_bytes
