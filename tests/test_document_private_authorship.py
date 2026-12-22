from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from humanity_os.app import create_app
from humanity_os.documents import DocumentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.fixture
def private_document(tmp_path):
    database = tmp_path / "private-document.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    author_id = "principal:document-author"
    admin_id = "principal:document-admin"
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """
            INSERT INTO principals(id, kind, display_name, status, created_at)
            VALUES (?, 'human', ?, 'active', ?)
            """,
            [
                (author_id, "Document author", now),
                (admin_id, "Document admin", now),
            ],
        )

    store = DocumentStore(database)
    document = store.create(
        "private-notes.md",
        "Private source material must not appear in another principal's search context.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )
    source = store.get_source_chunk(
        document["id"],
        document["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    assert source is not None
    return store, document, source, author_id, admin_id


@pytest.mark.parametrize("reader_role", ["owner", "admin"])
def test_owner_and_admin_cannot_read_another_authors_private_document(
    private_document, reader_role
):
    store, document, source, author_id, admin_id = private_document
    reader_id = OWNER_PRINCIPAL_ID if reader_role == "owner" else admin_id

    assert store.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )["id"] == document["id"]
    assert store.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) is None
    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) == []
    assert store.search(
        "private source material",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) == []
    packet = store.prepare_context(
        "private source material",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    )
    assert packet["passages"] == []
    assert packet["context"] == ""
    assert store.get_source_chunk(
        document["id"],
        document["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) is None
    assert store.verify_source(
        source,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) is False
    assert store.delete(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor="owner",
        actor_id=reader_id,
    ) is False
