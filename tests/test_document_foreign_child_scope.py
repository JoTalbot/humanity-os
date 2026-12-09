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
