from __future__ import annotations

import io
import sqlite3

from docx import Document
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_foreign_workspace_document_parent_cannot_expose_source_or_delete_children(tmp_path):
    database = tmp_path / "foreign-document-parent.sqlite3"
    app = create_app(str(database))
    second_workspace = "workspace:second-private"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'second-private', 'Second private', 'personal', 'private', ?,
                         '2026-12-17T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-17T00:00:00+00:00')""",
            ("membership:owner:second-private", second_workspace, OWNER_PRINCIPAL_ID),
        )

    source_document = Document()
    source_document.add_paragraph("Private source bytes belong to the original workspace.")
    source_bytes = io.BytesIO()
    source_document.save(source_bytes)
    created = app.state.document_store.create_binary(
        "private-source.docx",
        source_bytes.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    document_id = created["id"]
    chunk_id = created["chunks"][0]["id"]
    assert app.state.document_store.get_source_chunk(
        document_id,
        chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None

    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)
    foreign_scope = {"X-Humanity-Workspace": second_workspace}

    assert client.get(
        f"/v1/documents/{document_id}", headers=foreign_scope
    ).status_code == 404
    assert client.get(
        f"/v1/documents/{document_id}/source", headers=foreign_scope
    ).status_code == 404
    assert client.delete(
        f"/v1/documents/{document_id}",
        headers={**foreign_scope, "X-CSRF-Token": csrf},
    ).status_code == 404
    assert app.state.document_store.get_source_chunk(
        document_id,
        chunk_id,
        workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None

    owner_scope = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    assert client.get(
        f"/v1/documents/{document_id}", headers=owner_scope
    ).status_code == 200
    source_response = client.get(
        f"/v1/documents/{document_id}/source", headers=owner_scope
    )
    assert source_response.status_code == 200
    assert source_response.content == source_bytes.getvalue()
