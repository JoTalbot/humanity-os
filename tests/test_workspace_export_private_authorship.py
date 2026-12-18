from __future__ import annotations

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.documents import DocumentStore
from humanity_os.schema import OWNER_WORKSPACE_ID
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

    # Export remains available to the author, including the source document.
    author_export = store.export_workspace(
        workspace_id=workspace_id,
        principal_id=author_id,
    )
    assert [
        row["id"] for row in author_export["tables"]["documents"]
    ] == [document["id"]]

    # Workspace administration is not an implicit grant to another person's
    # personal-private resources. Aggregate export fails closed rather than
    # silently returning a partial archive.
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
            (workspace_id, author_id),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, ?, 'active', 'now')""",
            [
                ("membership:export-owner-private-author", workspace_id, author_id, "owner"),
                ("membership:export-owner-private-local", workspace_id, "principal:local-owner", "admin"),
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
            principal_id="principal:local-owner",
        )
