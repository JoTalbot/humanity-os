import sqlite3

import pytest

from humanity_os.backup_encryption import decrypt_backup_file, encrypt_backup_file
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_encrypted_backup_round_trip_and_permissions(tmp_path):
    original = tmp_path / "workspace.sqlite3"
    encrypted = tmp_path / "workspace.hosb"
    restored = tmp_path / "restored.sqlite3"
    original.write_bytes(b"sqlite backup bytes\x00with binary content" * 4096)

    encrypt_backup_file(original, encrypted, "correct horse battery staple")
    decrypt_backup_file(encrypted, restored, "correct horse battery staple")

    assert restored.read_bytes() == original.read_bytes()
    assert encrypted.stat().st_mode & 0o777 == 0o600
    assert restored.stat().st_mode & 0o777 == 0o600


def test_encrypted_backup_rejects_wrong_passphrase_and_removes_partial_output(tmp_path):
    original = tmp_path / "workspace.sqlite3"
    encrypted = tmp_path / "workspace.hosb"
    restored = tmp_path / "restored.sqlite3"
    original.write_bytes(b"private workspace")
    encrypt_backup_file(original, encrypted, "correct horse battery staple")

    with pytest.raises(ValueError, match="authentication failed"):
        decrypt_backup_file(encrypted, restored, "incorrect horse battery staple")
    assert not restored.exists()


def test_encrypted_backup_detects_tampering(tmp_path):
    original = tmp_path / "workspace.sqlite3"
    encrypted = tmp_path / "workspace.hosb"
    restored = tmp_path / "restored.sqlite3"
    original.write_bytes(b"private workspace")
    encrypt_backup_file(original, encrypted, "correct horse battery staple")
    damaged = bytearray(encrypted.read_bytes())
    damaged[len(damaged) // 2] ^= 0x01
    encrypted.write_bytes(damaged)

    with pytest.raises(ValueError, match="authentication failed"):
        decrypt_backup_file(encrypted, restored, "correct horse battery staple")
    assert not restored.exists()


def test_encrypted_backup_never_overwrites_and_requires_strong_passphrase(tmp_path):
    original = tmp_path / "workspace.sqlite3"
    encrypted = tmp_path / "workspace.hosb"
    original.write_bytes(b"data")
    encrypted.write_bytes(b"keep existing")
    with pytest.raises(FileExistsError):
        encrypt_backup_file(original, encrypted, "correct horse battery staple")
    assert encrypted.read_bytes() == b"keep existing"
    with pytest.raises(ValueError, match="at least 12"):
        encrypt_backup_file(original, tmp_path / "short.hosb", "too short")


def test_decryption_never_overwrites_existing_file(tmp_path):
    original = tmp_path / "workspace.sqlite3"
    encrypted = tmp_path / "workspace.hosb"
    restored = tmp_path / "restored.sqlite3"
    original.write_bytes(b"private workspace")
    encrypt_backup_file(original, encrypted, "correct horse battery staple")
    restored.write_bytes(b"keep existing")

    with pytest.raises(FileExistsError):
        decrypt_backup_file(encrypted, restored, "correct horse battery staple")
    assert restored.read_bytes() == b"keep existing"


def test_encrypted_sqlite_backup_verifies_after_decryption(tmp_path):
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "active.sqlite3"
    plaintext = tmp_path / "snapshot.sqlite3"
    encrypted = tmp_path / "snapshot.hosb"
    restored = tmp_path / "decrypted.sqlite3"
    store = KnowledgeStore(database)
    store.backup(plaintext)
    encrypt_backup_file(plaintext, encrypted, "correct horse battery staple")
    decrypt_backup_file(encrypted, restored, "correct horse battery staple")

    assert KnowledgeStore.verify_backup(restored) == 0


def test_encrypted_restore_preserves_encrypted_pre_restore_backup(tmp_path):
    from humanity_os.backup_encryption import restore_encrypted_backup
    from humanity_os.models import KnowledgeRecord
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "active.sqlite3"
    plaintext = tmp_path / "source.sqlite3"
    encrypted_source = tmp_path / "source.hosb"
    encrypted_safety = tmp_path / "pre-restore.hosb"
    safety_plaintext = tmp_path / "safety-decrypted.sqlite3"
    store = KnowledgeStore(database)
    store.create(KnowledgeRecord(kind="concept", title="Before", content="Original state", visibility="shared"), workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    store.backup(plaintext)
    encrypt_backup_file(plaintext, encrypted_source, "correct horse battery staple")
    store.create(KnowledgeRecord(kind="concept", title="After", content="Changed state", visibility="shared"), workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    restored_count = restore_encrypted_backup(
        database,
        encrypted_source,
        encrypted_safety,
        "correct horse battery staple",
    )

    assert restored_count == 1
    assert [record.title for record in KnowledgeStore(database).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == ["Before"]
    decrypt_backup_file(encrypted_safety, safety_plaintext, "correct horse battery staple")
    assert KnowledgeStore.verify_backup(safety_plaintext) == 2


def test_encrypted_restore_rejects_invalid_snapshot_without_replacing_active_state(tmp_path):
    from humanity_os.backup_encryption import restore_encrypted_backup
    from humanity_os.models import KnowledgeRecord
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "active.sqlite3"
    invalid_snapshot = tmp_path / "not-a-database.sqlite3"
    encrypted_source = tmp_path / "invalid-source.hosb"
    encrypted_safety = tmp_path / "pre-restore.hosb"
    safety_plaintext = tmp_path / "safety-decrypted.sqlite3"
    store = KnowledgeStore(database)
    store.create(KnowledgeRecord(kind="concept", title="Keep", content="Must survive", visibility="shared"), workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    invalid_snapshot.write_bytes(b"not a sqlite database")
    encrypt_backup_file(invalid_snapshot, encrypted_source, "correct horse battery staple")

    with pytest.raises(sqlite3.DatabaseError):
        restore_encrypted_backup(
            database,
            encrypted_source,
            encrypted_safety,
            "correct horse battery staple",
        )

    assert [record.title for record in KnowledgeStore(database).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == ["Keep"]
    decrypt_backup_file(encrypted_safety, safety_plaintext, "correct horse battery staple")
    assert KnowledgeStore.verify_backup(safety_plaintext) == 1


def test_encrypted_restore_preserves_private_authorship_and_workspace_scope(tmp_path):
    from humanity_os.app import create_app
    from humanity_os.backup_encryption import restore_encrypted_backup
    from humanity_os.models import KnowledgeRecord
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "private-active.sqlite3"
    plaintext = tmp_path / "private-source.sqlite3"
    encrypted_source = tmp_path / "private-source.hosb"
    encrypted_safety = tmp_path / "private-safety.hosb"
    safety_plaintext = tmp_path / "private-safety-decrypted.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    other_principal = "principal:encrypted-backup-admin"
    created_at = "2026-12-19T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Encrypted backup admin', 'active', ?)""",
            (other_principal, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', ?)""",
            (
                "membership:encrypted-backup-admin",
                OWNER_WORKSPACE_ID,
                other_principal,
                created_at,
            ),
        )

    private_record = KnowledgeRecord(
        kind="concept",
        title="Private before encrypted backup",
        content="Only the recorded author may read this.",
        visibility="private",
    )
    store.create(
        private_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    store.backup(plaintext)
    encrypt_backup_file(plaintext, encrypted_source, "correct horse battery staple")

    later_record = KnowledgeRecord(
        kind="concept",
        title="Private after encrypted backup",
        content="This row must disappear after restore.",
        visibility="private",
    )
    store.create(
        later_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert store.get(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None

    restored_count = restore_encrypted_backup(
        database,
        encrypted_source,
        encrypted_safety,
        "correct horse battery staple",
    )
    restored_app = create_app(str(database))
    restored_store = restored_app.state.knowledge_store

    assert restored_count == 1
    assert restored_store.get(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert restored_store.get(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert restored_store.get(
        later_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    with sqlite3.connect(database) as connection:
        authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (private_record.id,),
        ).fetchone()
    assert authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")

    decrypt_backup_file(encrypted_safety, safety_plaintext, "correct horse battery staple")
    assert KnowledgeStore.verify_backup(safety_plaintext) == 2
