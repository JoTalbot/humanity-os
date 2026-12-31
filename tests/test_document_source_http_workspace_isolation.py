import base64
import hashlib
import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_binary_source(database, document_id, workspace_id, payload):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'test-parser', '1', 1, ?, '[]', ?)""",
            (
                document_id,
                hashlib.sha256(payload).hexdigest(),
                base64.b64encode(payload).decode("ascii"),
                workspace_id,
            ),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES (
                   'document_sources', ?, ?, 'human', ?, 'personal_private',
                   '2026-12-31T00:00:00+00:00'
               )""",
            (document_id, workspace_id, OWNER_PRINCIPAL_ID),
        )


def test_document_source_http_route_isolates_known_foreign_document_ids(tmp_path):
    database = tmp_path / "document-source-http-tenant-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace_id = "workspace:document-source-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'document-source-foreign', 'Document Source Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:document-source-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    owner_document = app.state.document_store.create(
        "owner-source.txt",
        "Owner workspace source document.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = app.state.document_store.create(
        "foreign-source.txt",
        "Foreign workspace source document.",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    owner_source = b"%PDF-1.7 owner-workspace-source"
    foreign_source = b"%PDF-1.7 foreign-workspace-source-must-not-leak"
    _add_binary_source(database, owner_document["id"], OWNER_WORKSPACE_ID, owner_source)
    _add_binary_source(
        database, foreign_document["id"], foreign_workspace_id, foreign_source
    )

    client = TestClient(app, client=("127.0.0.1", 50941))
    session_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_source_response = client.get(
        f"/v1/documents/{owner_document['id']}/source",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_source_response.status_code == 200, owner_source_response.text
    assert owner_source_response.content == owner_source

    foreign_from_owner = client.get(
        f"/v1/documents/{foreign_document['id']}/source",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    missing_from_owner = client.get(
        "/v1/documents/document:known-missing/source",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert foreign_from_owner.status_code == 404
    assert foreign_from_owner.status_code == missing_from_owner.status_code
    assert foreign_from_owner.json() == missing_from_owner.json()
    assert foreign_source not in foreign_from_owner.content
    assert b"foreign-source.txt" not in foreign_from_owner.content

    foreign_source_response = client.get(
        f"/v1/documents/{foreign_document['id']}/source",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )
    assert foreign_source_response.status_code == 200, foreign_source_response.text
    assert foreign_source_response.content == foreign_source
    assert owner_source not in foreign_source_response.content

    owner_from_foreign = client.get(
        f"/v1/documents/{owner_document['id']}/source",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )
    assert owner_from_foreign.status_code == 404
    assert owner_source not in owner_from_foreign.content

    unknown_workspace = client.get(
        f"/v1/documents/{foreign_document['id']}/source",
        headers={"X-Humanity-Workspace": "workspace:document-source-unknown"},
    )
    assert unknown_workspace.status_code == 403
    assert foreign_source not in unknown_workspace.content
