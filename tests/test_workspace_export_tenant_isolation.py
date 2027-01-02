import json
import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_workspace_export_excludes_records_from_unselected_workspace(tmp_path):
    database = tmp_path / "workspace-export-tenant-isolation.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50722))

    foreign_workspace_id = "workspace:workspace-export-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'workspace-export-foreign', 'Workspace Export Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:workspace-export-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    # Use a real authenticated session: the test-only unauthenticated-local
    # mode intentionally pins requests to the owner workspace and ignores
    # workspace selection, which would make the reverse-direction assertion
    # exercise the wrong scope.
    session_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_record = KnowledgeRecord(
        kind="observation",
        title="Owner workspace full export record",
        content="OWNER-WORKSPACE-FULL-EXPORT-CONTENT",
        visibility="shared",
    )
    foreign_record = KnowledgeRecord(
        kind="observation",
        title="Foreign workspace full export record",
        content="FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK",
        visibility="shared",
    )
    app.state.knowledge_store.create(
        owner_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    app.state.knowledge_store.create(
        foreign_record,
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    # Documents and their indexed chunks are part of the aggregate workspace
    # export too; checking only knowledge rows would leave this resource family
    # outside the HTTP-level tenant-isolation assertion.
    owner_document = app.state.document_store.create(
        "owner-export-private-sentinel.txt",
        "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = app.state.document_store.create(
        "foreign-export-private-sentinel.txt",
        "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    owner_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )

    assert owner_response.status_code == 200, owner_response.text
    assert owner_record.id in owner_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" in owner_response.text
    assert foreign_record.id not in owner_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" not in owner_response.text
    assert owner_document["id"] in owner_response.text
    assert "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER" in owner_response.text
    assert foreign_document["id"] not in owner_response.text
    assert "foreign-export-private-sentinel.txt" not in owner_response.text
    assert "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK" not in owner_response.text

    foreign_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )

    assert foreign_response.status_code == 200, foreign_response.text
    assert foreign_record.id in foreign_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" in foreign_response.text
    assert owner_record.id not in foreign_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" not in foreign_response.text
    assert foreign_document["id"] in foreign_response.text
    assert "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK" in foreign_response.text
    assert owner_document["id"] not in foreign_response.text
    assert "owner-export-private-sentinel.txt" not in foreign_response.text
    assert "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER" not in foreign_response.text

    # A valid session must not turn an arbitrary workspace header into an
    # export capability. Unknown selections fail closed without disclosing
    # either workspace's records or document metadata.
    unknown_workspace_response = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": "workspace:workspace-export-unknown"},
    )

    assert unknown_workspace_response.status_code == 403
    assert owner_record.id not in unknown_workspace_response.text
    assert foreign_record.id not in unknown_workspace_response.text
    assert owner_document["id"] not in unknown_workspace_response.text
    assert foreign_document["id"] not in unknown_workspace_response.text
    assert "OWNER-WORKSPACE-FULL-EXPORT-CONTENT" not in unknown_workspace_response.text
    assert "FOREIGN-WORKSPACE-FULL-EXPORT-CONTENT-MUST-NOT-LEAK" not in unknown_workspace_response.text
    assert "OWNER-EXPORT-DOCUMENT-PRIVATE-MARKER" not in unknown_workspace_response.text
    assert "FOREIGN-EXPORT-DOCUMENT-PRIVATE-MARKER-MUST-NOT-LEAK" not in unknown_workspace_response.text


def test_workspace_export_keeps_document_source_bytes_scoped_to_selected_workspace(tmp_path):
    import base64
    import hashlib

    database = tmp_path / "workspace-export-document-source-isolation.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50723))

    foreign_workspace_id = "workspace:workspace-export-source-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'workspace-export-source-foreign',
                         'Workspace Export Source Foreign', 'shared', 'workspace', ?,
                         '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:workspace-export-source-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    session_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_document = app.state.document_store.create(
        "owner-source-export.txt",
        "OWNER-DOCUMENT-EXTRACTED-TEXT",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = app.state.document_store.create(
        "foreign-source-export.txt",
        "FOREIGN-DOCUMENT-EXTRACTED-TEXT",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    owner_source = b"OWNER-ORIGINAL-BINARY-SOURCE-MUST-STAY-IN-OWNER-WORKSPACE"
    foreign_source = b"FOREIGN-ORIGINAL-BINARY-SOURCE-MUST-NOT-LEAK"
    source_rows = (
        (owner_document["id"], owner_source, OWNER_WORKSPACE_ID,
         "OWNER-SOURCE-LOCATOR-PRIVATE-MARKER"),
        (foreign_document["id"], foreign_source, foreign_workspace_id,
         "FOREIGN-SOURCE-LOCATOR-PRIVATE-MARKER-MUST-NOT-LEAK"),
    )
    with sqlite3.connect(database) as connection:
        for document_id, source_bytes, workspace_id, locator_marker in source_rows:
            connection.execute(
                """INSERT INTO document_sources(
                       document_id, source_sha256, media_type, parser, parser_version,
                       page_count, source_bytes_base64, source_locators_json, workspace_id
                   ) VALUES (?, ?, 'application/octet-stream', 'test-parser', '1',
                             NULL, ?, ?, ?)""",
                (
                    document_id,
                    hashlib.sha256(source_bytes).hexdigest(),
                    base64.b64encode(source_bytes).decode("ascii"),
                    json.dumps([{"marker": locator_marker}]),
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

    owner_export = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_export.status_code == 200, owner_export.text
    owner_sources = owner_export.json()["tables"]["document_sources"]
    assert [row["document_id"] for row in owner_sources] == [owner_document["id"]]
    assert owner_sources[0]["source_bytes_base64"] == base64.b64encode(owner_source).decode("ascii")
    assert "OWNER-SOURCE-LOCATOR-PRIVATE-MARKER" in owner_sources[0]["source_locators_json"]
    assert foreign_document["id"] not in owner_export.text
    assert hashlib.sha256(foreign_source).hexdigest() not in owner_export.text
    assert base64.b64encode(foreign_source).decode("ascii") not in owner_export.text
    assert "FOREIGN-SOURCE-LOCATOR-PRIVATE-MARKER-MUST-NOT-LEAK" not in owner_export.text

    foreign_export = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )
    assert foreign_export.status_code == 200, foreign_export.text
    foreign_sources = foreign_export.json()["tables"]["document_sources"]
    assert [row["document_id"] for row in foreign_sources] == [foreign_document["id"]]
    assert foreign_sources[0]["source_bytes_base64"] == base64.b64encode(foreign_source).decode("ascii")
    assert "FOREIGN-SOURCE-LOCATOR-PRIVATE-MARKER-MUST-NOT-LEAK" in foreign_sources[0]["source_locators_json"]
    assert owner_document["id"] not in foreign_export.text
    assert hashlib.sha256(owner_source).hexdigest() not in foreign_export.text
    assert base64.b64encode(owner_source).decode("ascii") not in foreign_export.text
    assert "OWNER-SOURCE-LOCATOR-PRIVATE-MARKER" not in foreign_export.text

    # An authenticated session must not receive source material for an
    # arbitrary workspace selection, even when both valid workspaces contain
    # retained original bytes and locator metadata.
    unknown_export = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": "workspace:workspace-export-source-unknown"},
    )
    assert unknown_export.status_code == 403
    for document_id in (owner_document["id"], foreign_document["id"]):
        assert document_id not in unknown_export.text
    for source_bytes in (owner_source, foreign_source):
        assert hashlib.sha256(source_bytes).hexdigest() not in unknown_export.text
        assert base64.b64encode(source_bytes).decode("ascii") not in unknown_export.text
    assert "OWNER-SOURCE-LOCATOR-PRIVATE-MARKER" not in unknown_export.text
    assert "FOREIGN-SOURCE-LOCATOR-PRIVATE-MARKER-MUST-NOT-LEAK" not in unknown_export.text



def test_workspace_export_keeps_document_chunks_scoped_to_selected_workspace(tmp_path):
    database = tmp_path / "workspace-export-document-chunks-isolation.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50724))

    foreign_workspace_id = "workspace:workspace-export-chunks-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'workspace-export-chunks-foreign',
                         'Workspace Export Chunks Foreign', 'shared', 'workspace', ?,
                         '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:workspace-export-chunks-foreign-owner', ?, ?, 'owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )

    session_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_document = app.state.document_store.create(
        "owner-chunks-export.txt",
        "OWNER-CHUNK-PRIVATE-CONTENT-MARKER",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = app.state.document_store.create(
        "foreign-chunks-export.txt",
        "FOREIGN-CHUNK-PRIVATE-CONTENT-MARKER-MUST-NOT-LEAK",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        owner_chunks = connection.execute(
            "SELECT id, content FROM document_chunks WHERE document_id = ?",
            (owner_document["id"],),
        ).fetchall()
        foreign_chunks = connection.execute(
            "SELECT id, content FROM document_chunks WHERE document_id = ?",
            (foreign_document["id"],),
        ).fetchall()
    assert owner_chunks
    assert foreign_chunks

    owner_export = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_export.status_code == 200, owner_export.text
    owner_rows = owner_export.json()["tables"]["document_chunks"]
    assert {row["id"] for row in owner_rows} == {row[0] for row in owner_chunks}
    assert {row["content"] for row in owner_rows} == {row[1] for row in owner_chunks}
    assert not ({row["id"] for row in owner_rows} & {row[0] for row in foreign_chunks})
    assert "FOREIGN-CHUNK-PRIVATE-CONTENT-MARKER-MUST-NOT-LEAK" not in owner_export.text
    assert not any(row[0] in owner_export.text for row in foreign_chunks)

    foreign_export = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": foreign_workspace_id},
    )
    assert foreign_export.status_code == 200, foreign_export.text
    foreign_rows = foreign_export.json()["tables"]["document_chunks"]
    assert {row["id"] for row in foreign_rows} == {row[0] for row in foreign_chunks}
    assert {row["content"] for row in foreign_rows} == {row[1] for row in foreign_chunks}
    assert not ({row["id"] for row in foreign_rows} & {row[0] for row in owner_chunks})
    assert "OWNER-CHUNK-PRIVATE-CONTENT-MARKER" not in foreign_export.text
    assert not any(row[0] in foreign_export.text for row in owner_chunks)

    unknown_export = client.get(
        "/v1/workspace/export",
        headers={"X-Humanity-Workspace": "workspace:workspace-export-chunks-unknown"},
    )
    assert unknown_export.status_code == 403
    for chunk_id, content in owner_chunks + foreign_chunks:
        assert chunk_id not in unknown_export.text
        assert content not in unknown_export.text
