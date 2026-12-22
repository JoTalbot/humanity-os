import sqlite3

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_document_author(database, principal_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-15T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )


def test_document_private_authorship_filters_document_chunks_and_search(tmp_path):
    database = tmp_path / "document-private-authorship.sqlite3"
    app = create_app(str(database))
    author_id = "principal:document-private-author"
    _add_document_author(database, author_id)

    document = app.state.document_store.create(
        "private-source.txt",
        "Unique private-source sentinel for authorship filtering.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )
    document_id = document["id"]
    chunk_id = document["chunks"][0]["id"]

    # A workspace owner must not gain access to another member's personal-private
    # source, its chunk, or its searchable excerpt merely by owning the workspace.
    assert app.state.document_store.get(
        document_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert document_id not in {
        item["id"] for item in app.state.document_store.list(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    }
    assert app.state.document_store.get_source_chunk(
        document_id,
        chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert app.state.document_store.search(
        "private-source sentinel",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert app.state.document_store.delete(
        document_id,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    ) is False

    # The author retains access to the complete source and its provenance.
    authored = app.state.document_store.get(
        document_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    assert authored is not None
    assert authored["chunks"][0]["id"] == chunk_id
    assert authored["chunks"][0]["content"] == (
        "Unique private-source sentinel for authorship filtering."
    )
    source_chunk = app.state.document_store.get_source_chunk(
        document_id,
        chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    assert source_chunk is not None
    assert source_chunk["excerpt"] == authored["chunks"][0]["content"]
    assert [
        item["document_id"] for item in app.state.document_store.search(
            "private-source sentinel",
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=author_id,
        )
    ] == [document_id]
