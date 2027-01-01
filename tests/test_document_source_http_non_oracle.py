"""HTTP non-oracle regression for original document source URLs across workspaces."""

import hashlib
import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_original_source_url_is_indistinguishable_from_missing_foreign_source(
    tmp_path, monkeypatch
):
    database = tmp_path / "document-source-http-oracle.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:source-url-foreign"
    created_at = "2027-01-01T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'source-url-foreign', 'Source URL Foreign', 'personal',
                         'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:source-url-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    binary = b"%PDF-1.7 PRIVATE-SOURCE-URL-ORACLE-MARKER"
    extracted = "[Page 1] Private source URL oracle fixture."

    monkeypatch.setattr(
        "humanity_os.documents.parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=extracted,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="pypdf",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[{
                "kind": "pdf_page",
                "page": 1,
                "start_offset": 0,
                "end_offset": len(extracted),
            }],
        ),
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50952))
    client.cookies.set("humanity_session", session_token)

    upload = client.post(
        "/v1/documents/file",
        params={"filename": "private-source.pdf"},
        content=binary,
        headers={
            "Content-Type": "application/pdf",
            "X-CSRF-Token": csrf_token,
            "X-Humanity-Workspace": foreign_workspace,
        },
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]

    foreign_source = client.get(
        f"/v1/documents/{document_id}/source",
        headers={"X-Humanity-Workspace": foreign_workspace},
    )
    assert foreign_source.status_code == 200
    assert foreign_source.content == binary
    assert foreign_source.headers["cache-control"] == "no-store"

    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    known_foreign_source = client.get(
        f"/v1/documents/{document_id}/source", headers=owner_headers
    )
    missing_source = client.get(
        "/v1/documents/document:not-present-in-any-workspace/source",
        headers=owner_headers,
    )

    assert known_foreign_source.status_code == missing_source.status_code == 404
    assert known_foreign_source.json() == missing_source.json()
    assert document_id not in known_foreign_source.text
    assert binary.decode("ascii") not in known_foreign_source.text
    assert "PRIVATE-SOURCE-URL-ORACLE-MARKER" not in known_foreign_source.text

    unknown_workspace = client.get(
        f"/v1/documents/{document_id}/source",
        headers={"X-Humanity-Workspace": "workspace:source-url-unknown"},
    )
    assert unknown_workspace.status_code == 403
    assert document_id not in unknown_workspace.text
    assert "PRIVATE-SOURCE-URL-ORACLE-MARKER" not in unknown_workspace.text
