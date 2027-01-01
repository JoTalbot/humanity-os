"""Verify backup/restore retains document source and memory audit history."""

import base64
import hashlib
import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_restore_preserves_document_sources_chunks_and_memory_event_history(tmp_path, monkeypatch):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "verified-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    app = create_app(str(source_path))
    knowledge = app.state.knowledge_store
    knowledge.create(
        KnowledgeRecord(
            kind="observation",
            title="Restore count sentinel",
            content="The backup record count must remain stable.",
        )
    )
    documents = app.state.document_store
    memory = app.state.memory_store

    document = documents.create(
        "restore-source.txt",
        "A source document whose chunks and provenance must survive restore.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"\x00original-source\xff\x10"
    with sqlite3.connect(source_path) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'restore-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"),
                OWNER_WORKSPACE_ID,
            ),
        )
        chunk_id = connection.execute(
            "SELECT id FROM document_chunks WHERE document_id = ? ORDER BY ordinal LIMIT 1",
            (document["id"],),
        ).fetchone()[0]

    proposal = memory.create_proposal(
        title="Restore memory",
        content="Preserve the approved memory and its audit trail.",
        rationale="Backup/restore must preserve durable memory history.",
        source_document_id=document["id"],
        source_chunk_id=chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    approved = memory.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert approved is not None

    tables = (
        "documents",
        "document_chunks",
        "document_sources",
        "memory_proposals",
        "memory_items",
        "memory_events",
    )
    authorship_types = (
        "documents",
        "document_chunks",
        "memory_proposals",
        "memory_items",
        "memory_events",
    )

    def snapshot(database):
        with sqlite3.connect(database) as connection:
            result = {}
            for table in tables:
                result[table] = connection.execute(
                    f'SELECT * FROM "{table}" ORDER BY 1'
                ).fetchall()
            placeholders = ", ".join("?" for _ in authorship_types)
            result["resource_authorship"] = connection.execute(
                f"""SELECT resource_type, resource_id, workspace_id, actor_kind,
                           actor_id, visibility, created_at
                    FROM resource_authorship
                    WHERE resource_type IN ({placeholders})
                    ORDER BY resource_type, resource_id""",
                authorship_types,
            ).fetchall()
            return result

    expected = snapshot(source_path)
    assert expected["document_sources"]
    assert len(expected["document_chunks"]) >= 1
    assert sorted(row[3] for row in expected["memory_events"]) == [
        "proposal_approved",
        "proposal_created",
    ]

    knowledge.backup(backup_path)
    assert KnowledgeStore.verify_backup(backup_path) == 1

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Pre-restore target record",
        content="The safety backup must retain the database being replaced.",
    )
    target.create(target_record)

    def fail_replace(_source, _destination):
        raise OSError("simulated atomic replacement failure")

    monkeypatch.setattr("humanity_os.store.os.replace", fail_replace)
    try:
        target.restore(backup_path, safety_path)
    except OSError as error:
        assert str(error) == "simulated atomic replacement failure"
    else:
        raise AssertionError("restore unexpectedly published after replacement failure")

    # A failed publication must leave both the active database and its
    # separately verified pre-restore safety snapshot intact.
    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert KnowledgeStore.verify_backup(safety_path) == 1
    with sqlite3.connect(safety_path) as connection:
        assert connection.execute(
            "SELECT id FROM knowledge"
        ).fetchall() == [(target_record.id,)]
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []

    # Retry from the same verified source after the transient publication
    # fault is removed; the successful path must preserve the full domain data.
    safety_path.unlink()
    monkeypatch.undo()
    assert target.restore(backup_path, safety_path) == 1
    assert KnowledgeStore.verify_backup(safety_path) == 1
    with sqlite3.connect(safety_path) as connection:
        assert connection.execute(
            "SELECT id FROM knowledge"
        ).fetchall() == [(target_record.id,)]

    assert snapshot(target_path) == expected
    assert target.get(target_record.id) is None
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        restored_source = connection.execute(
            "SELECT source_sha256, source_bytes_base64 FROM document_sources WHERE document_id = ?",
            (document["id"],),
        ).fetchone()
    assert restored_source[0] == hashlib.sha256(source_bytes).hexdigest()
    assert base64.b64decode(restored_source[1]) == source_bytes


def test_restore_rejects_corrupt_payload_before_safety_backup_or_staging(tmp_path):
    import pytest
    from pydantic import ValidationError

    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "corrupt-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    source = KnowledgeStore(source_path)
    source.create(
        KnowledgeRecord(
            kind="observation",
            title="Valid source record",
            content="The source payload will be corrupted after backup.",
        )
    )
    source.backup(backup_path)
    with sqlite3.connect(backup_path) as connection:
        connection.execute("UPDATE knowledge SET payload = ?", ("{not-json",))

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Existing target record",
        content="A rejected restore must not change the active database.",
    )
    target.create(target_record)

    with pytest.raises(ValidationError):
        target.restore(backup_path, safety_path)

    # Source validation happens before the safety snapshot or staging begins.
    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_restore_rejects_document_source_hash_mismatch_before_publication(tmp_path):
    import pytest

    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "corrupt-source-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    app = create_app(str(source_path))
    document = app.state.document_store.create(
        "source-integrity.txt",
        "The source bytes must match their persisted SHA-256 digest.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"\\x00source-integrity\\xff"
    with sqlite3.connect(source_path) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'restore-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"),
                OWNER_WORKSPACE_ID,
            ),
        )

    app.state.knowledge_store.backup(backup_path)
    with sqlite3.connect(backup_path) as connection:
        # Keep SQLite structurally valid and Base64 decodable while corrupting
        # the integrity metadata for the original binary payload.
        connection.execute(
            "UPDATE document_sources SET source_sha256 = ? WHERE document_id = ?",
            ("0" * 64, document["id"]),
        )

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Existing target record",
        content="A rejected restore must leave the active database untouched.",
    )
    target.create(target_record)

    with pytest.raises(sqlite3.DatabaseError, match="document source payload"):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_restore_rejects_invalid_document_source_encoding_and_size_before_publication(
    tmp_path, monkeypatch
):
    import pytest

    import humanity_os.store as store_module

    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "invalid-source-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    app = create_app(str(source_path))
    document = app.state.document_store.create(
        "invalid-source.txt",
        "The restore verifier must reject malformed or oversized source bytes.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"oversized"
    encoded_source = base64.b64encode(source_bytes).decode("ascii")
    with sqlite3.connect(source_path) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/octet-stream', 'restore-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                encoded_source,
                OWNER_WORKSPACE_ID,
            ),
        )

    app.state.knowledge_store.backup(backup_path)
    with sqlite3.connect(backup_path) as connection:
        connection.execute(
            "UPDATE document_sources SET source_bytes_base64 = ? WHERE document_id = ?",
            ("%%%", document["id"]),
        )

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Existing target record",
        content="Rejected source metadata must not replace this database.",
    )
    target.create(target_record)

    with pytest.raises(sqlite3.DatabaseError, match="document source encoding"):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []

    # A valid, correctly hashed payload still fails when it exceeds the
    # configured parser limit; keep the fixture small by lowering that limit.
    with sqlite3.connect(backup_path) as connection:
        connection.execute(
            "UPDATE document_sources SET source_bytes_base64 = ?, source_sha256 = ? WHERE document_id = ?",
            (
                encoded_source,
                hashlib.sha256(source_bytes).hexdigest(),
                document["id"],
            ),
        )
    monkeypatch.setattr(store_module, "MAX_SOURCE_BYTES", len(source_bytes) - 1)

    with pytest.raises(sqlite3.DatabaseError, match="document source payload"):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_restore_keeps_active_database_when_safety_backup_creation_fails(
    tmp_path, monkeypatch
):
    import pytest

    source = KnowledgeStore(tmp_path / "source.sqlite3")
    source.create(
        KnowledgeRecord(
            kind="observation",
            title="Verified source",
            content="The restore source is valid but must not publish.",
        )
    )
    backup_path = tmp_path / "verified-backup.sqlite3"
    source.backup(backup_path)

    target_path = tmp_path / "target.sqlite3"
    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="A failed safety snapshot must leave this record active.",
    )
    target.create(target_record)
    safety_path = tmp_path / "pre-restore.sqlite3"

    def fail_safety_backup(_self, _destination):
        raise OSError("simulated safety backup failure")

    monkeypatch.setattr(KnowledgeStore, "backup", fail_safety_backup)

    with pytest.raises(OSError, match="safety backup failure"):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_backup_verification_rejects_oversized_encoded_source_before_decoding(
    tmp_path, monkeypatch
):
    import pytest

    import humanity_os.store as store_module

    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "oversized-source-backup.sqlite3"
    app = create_app(str(source_path))
    document = app.state.document_store.create(
        "oversized-source.txt",
        "The verifier must bound encoded input before allocating decoded bytes.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"payload larger than limit"
    encoded_source = base64.b64encode(source_bytes).decode("ascii")
    with sqlite3.connect(source_path) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/octet-stream', 'restore-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                encoded_source,
                OWNER_WORKSPACE_ID,
            ),
        )

    app.state.knowledge_store.backup(backup_path)
    monkeypatch.setattr(store_module, "MAX_SOURCE_BYTES", 2)

    def decoding_must_not_start(*_args, **_kwargs):
        raise AssertionError("oversized encoded source was decoded before rejection")

    monkeypatch.setattr(store_module.base64, "b64decode", decoding_must_not_start)
    with pytest.raises(sqlite3.DatabaseError, match="oversized"):
        KnowledgeStore.verify_backup(backup_path)


def test_restore_rejects_foreign_key_corruption_before_safety_backup_or_staging(
    tmp_path,
):
    import pytest

    source = KnowledgeStore(tmp_path / "source.sqlite3")
    source.create(
        KnowledgeRecord(
            kind="observation",
            title="Verified source",
            content="A foreign-key-invalid backup must never be published.",
        )
    )
    backup_path = tmp_path / "corrupt-foreign-key-backup.sqlite3"
    source.backup(backup_path)

    # Keep SQLite's page structure valid while adding an orphaned relational
    # reference. The verifier must inspect FK integrity independently of the
    # ordinary integrity_check result.
    with sqlite3.connect(backup_path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executescript(
            """
            CREATE TABLE restore_fk_parent (id INTEGER PRIMARY KEY);
            CREATE TABLE restore_fk_child (
                id INTEGER PRIMARY KEY,
                parent_id INTEGER NOT NULL
                    REFERENCES restore_fk_parent(id)
            );
            INSERT INTO restore_fk_child(id, parent_id) VALUES (1, 999);
            """
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall()

    target_path = tmp_path / "target.sqlite3"
    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="Rejected restore must leave the active database unchanged.",
    )
    target.create(target_record)
    safety_path = tmp_path / "pre-restore.sqlite3"

    with pytest.raises(sqlite3.DatabaseError, match="foreign key check failed"):
        KnowledgeStore.verify_backup(backup_path)
    with pytest.raises(sqlite3.DatabaseError, match="foreign key check failed"):
        target.restore(backup_path, safety_path)

    # Validation precedes both safety-backup creation and restore staging.
    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

def test_restore_rejects_symlink_source_without_touching_active_database(tmp_path):
    import pytest

    source = KnowledgeStore(tmp_path / "source.sqlite3")
    source.create(
        KnowledgeRecord(
            kind="observation",
            title="Verified source",
            content="A symlink must not be accepted as a restore source.",
        )
    )
    backup_path = tmp_path / "verified-backup.sqlite3"
    source.backup(backup_path)
    symlink_path = tmp_path / "restore-source-link.sqlite3"
    symlink_path.symlink_to(backup_path)

    target_path = tmp_path / "target.sqlite3"
    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="Rejecting a symlink must preserve this database.",
    )
    target.create(target_record)
    safety_path = tmp_path / "pre-restore.sqlite3"

    with pytest.raises(ValueError, match="regular file, not a symlink"):
        target.restore(symlink_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_restore_rejects_symlink_safety_backup_without_touching_target(tmp_path):
    import pytest

    source = KnowledgeStore(tmp_path / "source.sqlite3")
    source.create(
        KnowledgeRecord(
            kind="observation",
            title="Verified source",
            content="A safety-backup symlink must never be followed or replaced.",
        )
    )
    backup_path = tmp_path / "verified-backup.sqlite3"
    source.backup(backup_path)

    target_path = tmp_path / "target.sqlite3"
    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="A rejected safety destination must preserve the active database.",
    )
    target.create(target_record)

    protected_path = tmp_path / "protected-outside-file.txt"
    protected_path.write_text("preserve this unrelated file", encoding="utf-8")
    safety_link = tmp_path / "pre-restore.sqlite3"
    safety_link.symlink_to(protected_path)

    with pytest.raises(FileExistsError):
        target.restore(backup_path, safety_link)

    # Backup creation uses exclusive creation: it must reject the symlink
    # rather than follow it and overwrite an unrelated destination.
    assert safety_link.is_symlink()
    assert safety_link.resolve() == protected_path
    assert protected_path.read_text(encoding="utf-8") == "preserve this unrelated file"
    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_restore_rejects_existing_safety_backup_without_overwriting_it(tmp_path):
    import pytest

    source = KnowledgeStore(tmp_path / "source.sqlite3")
    source.create(
        KnowledgeRecord(
            kind="observation",
            title="Verified source",
            content="A pre-existing safety destination must never be overwritten.",
        )
    )
    backup_path = tmp_path / "verified-backup.sqlite3"
    source.backup(backup_path)

    target_path = tmp_path / "target.sqlite3"
    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="A rejected safety destination must preserve the active database.",
    )
    target.create(target_record)

    safety_path = tmp_path / "pre-restore.sqlite3"
    protected_bytes = b"existing safety artifact must remain byte-for-byte unchanged"
    safety_path.write_bytes(protected_bytes)

    with pytest.raises(FileExistsError):
        target.restore(backup_path, safety_path)

    assert safety_path.read_bytes() == protected_bytes
    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



@pytest.mark.parametrize(
    "locators_json",
    [
        "{not-json",
        "{}",
        '[{"kind":"pdf_page","start_offset":0,"end_offset":999,"page":1}]',
    ],
)
def test_restore_rejects_invalid_document_source_locators_before_safety_backup_or_staging(
    tmp_path, locators_json
):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "invalid-locators-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    app = create_app(str(source_path))
    document = app.state.document_store.create(
        "source-locators.txt",
        "The backup must retain valid source locator provenance.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"verified-source-locator-payload"
    with sqlite3.connect(source_path) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'restore-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"),
                OWNER_WORKSPACE_ID,
            ),
        )

    app.state.knowledge_store.backup(backup_path)
    with sqlite3.connect(backup_path) as connection:
        connection.execute(
            "UPDATE document_sources SET source_locators_json = ? WHERE document_id = ?",
            (locators_json, document["id"]),
        )

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="Invalid source locators must not replace the active database.",
    )
    target.create(target_record)

    with pytest.raises(sqlite3.DatabaseError, match="document source locators"):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_backup_and_restore_reject_orphan_document_source_without_foreign_key(
    tmp_path,
):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "orphan-source-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    app = create_app(str(source_path))
    document = app.state.document_store.create(
        "orphan-source.txt",
        "A source row must never be silently skipped when its document is missing.",
    )
    source_bytes = b"orphan-source-payload"
    with sqlite3.connect(source_path) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'restore-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"),
                OWNER_WORKSPACE_ID,
            ),
        )

    app.state.knowledge_store.backup(backup_path)

    # Simulate a damaged/legacy schema that omitted the FK constraint. A plain
    # PRAGMA foreign_key_check cannot detect an orphan when no FK is declared.
    with sqlite3.connect(backup_path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            "CREATE TABLE document_sources_unconstrained AS "
            "SELECT * FROM document_sources"
        )
        connection.execute("DROP TABLE document_sources")
        connection.execute(
            "ALTER TABLE document_sources_unconstrained RENAME TO document_sources"
        )
        connection.execute(
            "UPDATE document_sources SET document_id = ?",
            ("missing-document-id",),
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    with pytest.raises(
        sqlite3.DatabaseError, match="document source without a matching document"
    ):
        KnowledgeStore.verify_backup(backup_path)

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="An orphaned source row must not replace this database.",
    )
    target.create(target_record)

    with pytest.raises(
        sqlite3.DatabaseError, match="document source without a matching document"
    ):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.list() == [target_record]
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

def test_restore_rejects_active_database_symlink_before_safety_backup_or_staging(
    tmp_path,
):
    source = KnowledgeStore(tmp_path / "source.sqlite3")
    source.create(
        KnowledgeRecord(
            kind="observation",
            title="Verified source",
            content="The restore source is valid but the active database path is unsafe.",
        )
    )
    backup_path = tmp_path / "verified-backup.sqlite3"
    source.backup(backup_path)

    real_target_path = tmp_path / "real-target.sqlite3"
    target = KnowledgeStore(real_target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Active target",
        content="A symlinked active path must not be replaced.",
    )
    target.create(target_record)

    active_link = tmp_path / "target.sqlite3"
    active_link.symlink_to(real_target_path)
    target.database_path = str(active_link)
    safety_path = tmp_path / "pre-restore.sqlite3"

    with pytest.raises(ValueError, match="database symlink"):
        target.restore(backup_path, safety_path)

    assert active_link.is_symlink()
    assert target.get(target_record.id) == target_record
    assert KnowledgeStore.verify_backup(real_target_path) == 1
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(real_target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
