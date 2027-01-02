"""Reject malformed source-locator metadata before publishing a restore."""

import base64
import hashlib
import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


@pytest.mark.parametrize(
    "source_locators_json",
    [
        pytest.param("{", id="malformed-json"),
        pytest.param('{"kind":"docx_paragraph"}', id="json-object-not-list"),
        pytest.param('[{"kind":"page"}, "not-a-locator-object"]', id="list-with-invalid-entry"),
        pytest.param(
            '[{"kind":"pdf_page","start_offset":0,"end_offset":1,"page":2}]',
            id="page-outside-source",
        ),
        pytest.param(
            '[{"kind":"pdf_page","start_offset":0,"end_offset":999,"page":1}]',
            id="offset-outside-extracted-text",
        ),
        pytest.param(
            '[{"kind":"pdf_page","start_offset":0,"end_offset":1,"page":true}]',
            id="boolean-page-number",
        ),
        pytest.param(
            '[{"kind":"docx_paragraph","start_offset":0,"end_offset":1,"paragraph":0}]',
            id="locator-kind-media-type-mismatch",
        ),
        pytest.param(
            '[{"kind":"unknown","start_offset":0,"end_offset":1}]',
            id="unknown-locator-kind",
        ),
        pytest.param(
            '[{"kind":"pdf_page","start_offset":-1,"end_offset":1,"page":1}]',
            id="negative-start-offset",
        ),
    ],
)
def test_restore_rejects_invalid_document_source_locators_before_safety_backup(
    tmp_path, source_locators_json
):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "malformed-locators.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    app = create_app(str(source_path))
    document = app.state.document_store.create(
        "source-locators.txt",
        "The source locator manifest must be a JSON array of locator objects.",
    )
    source_bytes = b"source-locator-integrity"
    with sqlite3.connect(source_path) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'restore-fixture', '1', 1, ?, ?, ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"),
                source_locators_json,
                OWNER_WORKSPACE_ID,
            ),
        )

    app.state.knowledge_store.backup(backup_path)
    with pytest.raises(sqlite3.DatabaseError, match="source locators"):
        KnowledgeStore.verify_backup(backup_path)

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Existing target record",
        content="Rejected source metadata must not replace this database.",
    )
    target.create(target_record)

    with pytest.raises(sqlite3.DatabaseError, match="source locators"):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
