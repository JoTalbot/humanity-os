from __future__ import annotations

import hashlib
import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.fixture(autouse=True)
def use_in_process_parser(monkeypatch):
    from humanity_os import document_parsers, documents

    monkeypatch.setattr(
        documents,
        "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: document_parsers.parse_document(filename, data),
    )


def test_document_child_ids_cannot_be_rebound_to_another_parent_or_workspace(tmp_path):
    database = tmp_path / "nested-document-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign', 'Foreign', 'personal', 'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-16T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:owner:foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                "2026-12-16T00:00:00+00:00",
            ),
        )

    local = store.create(
        "local.txt",
        "Local parent owns this exact source chunk.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign = store.create(
        "foreign.txt",
        "Foreign parent owns a different source chunk.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    local_chunk_id = local["chunks"][0]["id"]
    foreign_chunk_id = foreign["chunks"][0]["id"]

    # A valid child ID is not sufficient: it must belong to the supplied parent.
    assert store.get_source_chunk(
        local["id"], foreign_chunk_id, workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert store.get_source_chunk(
        foreign["id"], local_chunk_id, workspace_id=OWNER_WORKSPACE_ID
    ) is None

    # Even the correct foreign parent/child pair is invisible in the local workspace.
    assert store.get_source_chunk(
        foreign["id"], foreign_chunk_id, workspace_id=OWNER_WORKSPACE_ID
    ) is None

    foreign_source = store.get_source_chunk(
        foreign["id"], foreign_chunk_id, workspace_id=foreign_workspace
    )
    assert foreign_source is not None
    assert store.verify_source(foreign_source, workspace_id=foreign_workspace)

    # Rebinding the known foreign child to a local parent must invalidate provenance.
    rebound_source = {**foreign_source, "document_id": local["id"]}
    assert not store.verify_source(rebound_source, workspace_id=OWNER_WORKSPACE_ID)


def test_document_store_defaults_to_owner_and_fails_closed_for_explicit_missing_scope(
    tmp_path, monkeypatch
):
    from humanity_os import documents
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument
    from humanity_os.documents import DocumentStore

    database = tmp_path / "document-store-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    foreign_workspace = "workspace:foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign', 'Foreign', 'personal', 'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-23T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:owner:foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                "2026-12-23T00:00:00+00:00",
            ),
        )

    local = store.create(
        "local.txt", "Owner workspace evidence.",
        workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign = store.create(
        "foreign.txt", "Foreign workspace evidence.",
        workspace_id=foreign_workspace, actor_id=OWNER_PRINCIPAL_ID,
    )

    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    binary = b"bounded-docx-source"

    def fake_parser(filename, data, *, ocr_enabled=False):
        return ParsedDocument(
            filename=filename,
            media_type=media_type,
            text="Binary source evidence.",
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="python-docx",
            parser_version=PARSER_VERSION,
            page_count=None,
            source_locators=[],
        )

    monkeypatch.setattr(documents, "parse_document_isolated", fake_parser)
    binary_document = store.create_binary(
        "source.docx", binary, media_type,
        workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
    )

    # Omitted scope retains legacy owner-workspace behavior.
    assert store.get(local["id"])["id"] == local["id"]
    assert store.get(foreign["id"]) is None
    assert [item["id"] for item in store.list()] == [binary_document["id"], local["id"]]
    assert {item["document_id"] for item in store.search("evidence")} == {
        local["id"], binary_document["id"]
    }
    assert store.get_source_file(binary_document["id"])["content"] == binary
    local_source = store.get_source_chunk(
        local["id"], local["chunks"][0]["id"]
    )
    assert local_source is not None
    assert store.verify_source(local_source)

    # An explicitly absent workspace is not an invitation to query all tenants.
    assert store.get(foreign["id"], workspace_id=None) is None
    assert store.get_source_file(binary_document["id"], workspace_id=None) is None
    assert store.get_source_chunk(
        local["id"], local["chunks"][0]["id"], workspace_id=None
    ) is None
    assert not store.verify_source(local_source, workspace_id=None)
    assert store.list(workspace_id=None) == []
    assert store.search("evidence", workspace_id=None) == []
    assert store.prepare_context("evidence", workspace_id=None)["passages"] == []
    assert store.delete(foreign["id"], workspace_id=None) is False
    assert store.delete(foreign["id"]) is False
    assert store.get(foreign["id"], workspace_id=foreign_workspace)["id"] == foreign["id"]
    assert store.delete(foreign["id"], workspace_id=foreign_workspace) is True
