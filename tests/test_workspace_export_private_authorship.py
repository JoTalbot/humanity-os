from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.documents import DocumentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_workspace_export_denies_admin_foreign_personal_private_document(tmp_path):
    database = tmp_path / "workspace-export-private.sqlite3"
    create_app(str(database))

    author_id = "principal:export-private-author"
    admin_id = "principal:export-private-admin"
    workspace_id = "workspace:export-private-shared"
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', 'now')""",
            [
                (author_id, "Private document author"),
                (admin_id, "Workspace administrator"),
            ],
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'export-private', 'Export private test', 'shared',
                         'workspace', ?, 'now')""",
            (workspace_id, author_id),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, ?, 'active', 'now')""",
            [
                ("membership:export-private-author", workspace_id, author_id, "owner"),
                ("membership:export-private-admin", workspace_id, admin_id, "admin"),
            ],
        )

    document = DocumentStore(database).create(
        "private-export.txt",
        "Personal-private content must not be included in an admin workspace export.",
        workspace_id=workspace_id,
        actor_id=author_id,
    )
    store = KnowledgeStore(database)

    author_export = store.export_workspace(
        workspace_id=workspace_id,
        principal_id=author_id,
    )
    assert [row["id"] for row in author_export["tables"]["documents"]] == [document["id"]]

    # Workspace administration is not an implicit grant to another person's
    # personal-private resources. Aggregate export fails closed, not partially.
    with pytest.raises(PermissionError, match="personal-private resources"):
        store.export_workspace(
            workspace_id=workspace_id,
            principal_id=admin_id,
        )


def test_workspace_export_denies_owner_export_of_another_authors_private_document(tmp_path):
    database = tmp_path / "workspace-export-owner-private.sqlite3"
    create_app(str(database))

    author_id = "principal:export-owner-private-author"
    workspace_id = "workspace:export-owner-private-shared"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private document author', 'active', 'now')""",
            (author_id,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'export-owner-private', 'Owner export test', 'shared',
                         'workspace', ?, 'now')""",
            (workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, ?, 'active', 'now')""",
            [
                ("membership:export-owner-private-owner", workspace_id, OWNER_PRINCIPAL_ID, "owner"),
                ("membership:export-owner-private-author", workspace_id, author_id, "editor"),
            ],
        )

    DocumentStore(database).create(
        "private-export.txt",
        "Owner must not receive another author's private material by role alone.",
        workspace_id=workspace_id,
        actor_id=author_id,
    )

    with pytest.raises(PermissionError, match="personal-private resources"):
        KnowledgeStore(database).export_workspace(
            workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        )

@pytest.mark.parametrize(
    ("resource_type", "resource_id_selector"),
    [
        ("documents", "document"),
        ("document_chunks", "chunk"),
    ],
)
def test_workspace_export_fails_closed_when_document_authorship_row_is_missing(
    tmp_path, resource_type, resource_id_selector
):
    database = tmp_path / f"workspace-export-missing-{resource_type}.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    document = DocumentStore(database).create(
        "private-source.txt",
        "Private source material must not be exported without authorship metadata.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    resource_id = (
        document["id"]
        if resource_id_selector == "document"
        else document["chunks"][0]["id"]
    )

    with sqlite3.connect(database) as connection:
        deleted = connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = ? AND resource_id = ?""",
            (resource_type, resource_id),
        )
        assert deleted.rowcount == 1

    response = client.get("/v1/workspace/export")
    assert response.status_code == 403
    assert "complete resource authorship metadata" in response.json()["detail"]
