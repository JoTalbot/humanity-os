from __future__ import annotations

import sqlite3

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _resource_snapshot(database):
    with sqlite3.connect(database) as connection:
        snapshot = {}
        for table in ("documents", "document_chunks", "document_sources", "resource_authorship"):
            snapshot[table] = connection.execute(
                f'SELECT * FROM "{table}" ORDER BY 1'
            ).fetchall()
        return snapshot


def test_document_chunk_id_cannot_be_replayed_under_another_parent(tmp_path):
    database = tmp_path / "document-parent-child-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store

    parent = store.create(
        "parent.txt",
        "Parent document content with its own chunk identifier.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    sibling = store.create(
        "sibling.txt",
        "Sibling document content with a different chunk identifier.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    parent_chunk_id = parent["chunks"][0]["id"]
    sibling_chunk_id = sibling["chunks"][0]["id"]
    before = _resource_snapshot(database)

    assert store.get_source_chunk(
        parent["id"],
        parent_chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None

    # A valid child ID from another real document must not resolve beneath
    # the requested parent, even though both records share the workspace.
    assert store.get_source_chunk(
        parent["id"],
        sibling_chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert _resource_snapshot(database) == before


def test_document_chunk_lookup_rejects_parent_from_another_workspace_scope(tmp_path):
    database = tmp_path / "document-chunk-workspace-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    document = store.create(
        "scoped.txt",
        "A real parent and child bound to the owner workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk_id = document["chunks"][0]["id"]
    before = _resource_snapshot(database)

    assert store.get_source_chunk(
        document["id"],
        chunk_id,
        workspace_id="workspace:unrelated",
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert _resource_snapshot(database) == before
