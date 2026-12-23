from __future__ import annotations

import base64
import hashlib
import sqlite3

import pytest

from humanity_os import documents
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_store_fails_closed_when_authorship_registry_is_missing(
    tmp_path, monkeypatch
):
    database = tmp_path / "missing-document-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    document = store.create(
        "private-source.txt",
        "The orchid passage must not be exposed without authorship metadata.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"private original document bytes"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                "application/octet-stream",
                "test-parser",
                "1",
                None,
                base64.b64encode(source_bytes).decode("ascii"),
                "[]",
                OWNER_WORKSPACE_ID,
            ),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES ('document_sources', ?, ?, 'human', ?, 'personal_private', ?)""",
            (
                document["id"],
                OWNER_WORKSPACE_ID,
                OWNER_PRINCIPAL_ID,
                "2026-12-23T00:00:00+00:00",
            ),
        )

    chunk = document["chunks"][0]
    provenance = store.get_source_chunk(
        document["id"], chunk["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert provenance is not None
    assert store.verify_source(
        provenance,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert store.get_source_file(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["content"] == source_bytes

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get_source_file(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get_source_chunk(
        document["id"], chunk["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert not store.verify_source(
        provenance,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert store.search(
        "orchid passage", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.prepare_context(
        "orchid passage", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["passages"] == []
    assert not store.delete(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    monkeypatch.setattr(
        documents,
        "parse_document_isolated",
        lambda *args, **kwargs: pytest.fail("parser must not run without authorship registry"),
    )
    with pytest.raises(PermissionError, match="resource authorship registry"):
        store.create(
            "new.txt", "must not be stored",
            workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(PermissionError, match="resource authorship registry"):
        store.create_binary(
            "new.pdf", b"%PDF-1.7", "application/pdf",
            workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM document_chunks WHERE document_id = ?",
            (document["id"],),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM document_sources WHERE document_id = ?",
            (document["id"],),
        ).fetchone()[0] == 1
