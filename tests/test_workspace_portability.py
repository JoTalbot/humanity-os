import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.cli import main
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_full_workspace_export_covers_domain_history_and_excludes_secrets(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Export me", "content": "Portable content"},
    )
    assert created.status_code == 201
    record = created.json()
    updated = client.put(
        f"/v1/knowledge/{record['id']}",
        json={"kind": "observation", "title": "Export me v2", "content": "Updated content"},
    )
    assert updated.status_code == 200

    response = client.get("/v1/workspace/export")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    document = response.json()
    assert document["format"] == "humanity-os-workspace"
    assert document["schema_version"] == "1.5.0"
    assert len(document["tables"]["knowledge"]) == 1
    assert len(document["tables"]["knowledge_revisions"]) == 2
    assert "auth_audit_events" in document["tables"]
    assert "owner_identity" not in document["tables"]
    assert "auth_sessions" not in document["tables"]
    assert "auth_login_limits" not in document["tables"]
    assert "principal_credentials" not in document["tables"]
    assert all("password_hash" not in row for rows in document["tables"].values() for row in rows)

    integrity = document.pop("integrity")
    canonical = json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    assert integrity["algorithm"] == "sha256"
    assert integrity["canonical_document_sha256"] == hashlib.sha256(canonical).hexdigest()


def test_workspace_export_denies_another_principals_personal_private_resources(tmp_path):
    from humanity_os.schema import OWNER_WORKSPACE_ID

    database = tmp_path / "private-export.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Another author's private record",
            "content": "This must not appear in a workspace-wide export.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201
    record_id = created.json()["id"]

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second author', 'active', '2026-12-17T00:00:00Z')""",
            ("principal:second-author",),
        )
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = 'knowledge' AND resource_id = ?",
            (record_id,),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind,
                   actor_id, visibility, created_at
               ) VALUES ('knowledge', ?, ?, 'human', ?, 'personal_private',
                         '2026-12-17T00:00:00Z')""",
            (record_id, OWNER_WORKSPACE_ID, "principal:second-author"),
        )

    response = client.get("/v1/workspace/export")
    assert response.status_code == 403
    assert "personal-private resources authored by another principal" in response.json()["detail"]


def test_workspace_export_uses_explicit_principal_for_private_authorship(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "principal-aware-export.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Second principal private record",
            "content": "Only the attributed principal may export this workspace.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201
    record_id = created.json()["id"]

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second author', 'active', '2026-12-17T00:00:00Z')""",
            ("principal:second-author",),
        )
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = 'knowledge' AND resource_id = ?",
            (record_id,),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind,
                   actor_id, visibility, created_at
               ) VALUES ('knowledge', ?, ?, 'human', ?, 'personal_private',
                         '2026-12-17T00:00:00Z')""",
            (record_id, OWNER_WORKSPACE_ID, "principal:second-author"),
        )

    store = KnowledgeStore(database)
    with pytest.raises(PermissionError, match="authored by another principal"):
        store.export_workspace(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    exported = store.export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:second-author",
    )
    assert [row["id"] for row in exported["tables"]["knowledge"]] == [record_id]


def test_workspace_export_allows_system_authored_private_revisions_of_own_record(tmp_path):
    database = tmp_path / "system-revision-export.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Owner's private history",
            "content": "The owner-authored record has system-attributed immutable revisions.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201
    record_id = created.json()["id"]
    updated = client.put(
        f"/v1/knowledge/{record_id}",
        json={
            "kind": "observation",
            "title": "Owner's private history updated",
            "content": "The second immutable revision remains portable.",
            "visibility": "private",
        },
    )
    assert updated.status_code == 200

    response = client.get("/v1/workspace/export")
    assert response.status_code == 200
    exported = response.json()["tables"]
    assert len(exported["knowledge"]) == 1
    revisions = [row for row in exported["knowledge_revisions"] if row["record_id"] == record_id]
    assert len(revisions) == 2


def test_workspace_export_denies_system_authored_private_root_resource(tmp_path):
    from humanity_os.schema import OWNER_WORKSPACE_ID

    database = tmp_path / "system-root-export.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Unattributed private root",
            "content": "System attribution alone must not authorize export.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201
    record_id = created.json()["id"]

    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = 'knowledge' AND resource_id = ?",
            (record_id,),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind,
                   actor_id, visibility, created_at
               ) VALUES ('knowledge', ?, ?, 'system', NULL, 'personal_private',
                         '2026-12-17T00:00:00Z')""",
            (record_id, OWNER_WORKSPACE_ID),
        )

    response = client.get("/v1/workspace/export")
    assert response.status_code == 403
    assert "personal-private resources authored by another principal" in response.json()["detail"]



def test_workspace_export_denies_system_event_linked_to_unowned_private_proposal(tmp_path):
    database = tmp_path / "system-event-unowned-proposal.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))

    from humanity_os.memory import MemoryStore
    from humanity_os.schema import OWNER_WORKSPACE_ID

    proposal = MemoryStore(database).create_proposal(
        title="Agent-originated private proposal",
        content="This system-authored proposal is not owned by the exporting human.",
        rationale="Regression fixture for event export authorization.",
        actor="agent",
        actor_id=None,
        actor_kind="system",
        workspace_id=OWNER_WORKSPACE_ID,
    )
    assert proposal["status"] == "pending_review"

    response = client.get("/v1/workspace/export")
    assert response.status_code == 403
    assert "personal-private resources authored by another principal" in response.json()["detail"]


def test_workspace_export_denies_service_authored_personal_private_resources(tmp_path):
    from humanity_os.schema import OWNER_WORKSPACE_ID

    database = tmp_path / "service-private-export.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Service-owned private record",
            "content": "A service-private record must not be exported to a human.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201
    record_id = created.json()["id"]

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO service_identities(id, name, status, created_at)
               VALUES ('service:private-worker', 'Private worker', 'active',
                       '2026-12-17T00:00:00Z')"""
        )
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = 'knowledge' AND resource_id = ?",
            (record_id,),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind,
                   actor_id, visibility, created_at
               ) VALUES ('knowledge', ?, ?, 'service', 'service:private-worker',
                         'personal_private', '2026-12-17T00:00:00Z')""",
            (record_id, OWNER_WORKSPACE_ID),
        )

    response = client.get("/v1/workspace/export")
    assert response.status_code == 403
    assert "personal-private resources authored by another principal" in response.json()["detail"]


def test_full_workspace_export_requires_authentication_by_default(tmp_path):
    app = create_app(str(tmp_path / "strict.sqlite3"))
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.get("/v1/workspace/export").status_code == 401


def test_cli_workspace_deletion_requires_backup_and_removes_active_database(
    tmp_path, monkeypatch, capsys
):
    database = tmp_path / "active.sqlite3"
    backup = tmp_path / "pre-delete.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Delete target", "content": "Private"},
    ).status_code == 201

    monkeypatch.setenv("HUMANITY_OS_DB", str(database))
    monkeypatch.setattr(
        "sys.argv",
        ["humanity-os", "--delete-workspace", "--safety-backup", str(backup), "--confirm-delete"],
    )
    main()

    assert not database.exists()
    assert backup.exists()
    assert KnowledgeStore.verify_backup(backup) == 1
    output = capsys.readouterr().out
    assert "Verified safety backup retained" in output
    assert "not erased" in output

def test_portable_workspace_import_round_trips_domain_history_and_resets_identity(tmp_path):
    source_db = tmp_path / "source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    created = source_client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Portable", "content": "Original"},
    ).json()
    source_client.put(
        f"/v1/knowledge/{created['id']}",
        json={"kind": "concept", "title": "Portable v2", "content": "Updated"},
    )
    export_path = tmp_path / "workspace.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source_db).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID), ensure_ascii=False),
        encoding="utf-8",
    )

    target_db = tmp_path / "target.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    target_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Old target", "content": "Must be backed up"},
    )
    safety_backup = tmp_path / "pre-import.sqlite3"

    count = KnowledgeStore(target_db).import_workspace(export_path, safety_backup)

    imported = KnowledgeStore(target_db)
    assert count == 1
    assert imported.get(created["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID).content == "Updated"
    assert [item.revision for item in imported.list_revisions(created["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [2, 1]
    assert imported.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0].title == "Portable v2"
    assert KnowledgeStore.verify_backup(safety_backup) == 1
    from humanity_os.auth import AuthStore

    assert not AuthStore(target_db).has_owner()


def test_import_preserves_private_visibility_and_source_detached_history(tmp_path):
    source_db = tmp_path / "source-detached.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    private = source_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Private import", "content": "Keep private"},
    ).json()
    document = source_client.post(
        "/v1/documents",
        json={"filename": "memory.md", "content": "Source-backed memory"},
    ).json()
    proposal = source_client.post(
        "/v1/memory/proposals",
        json={
            "title": "Durable source fact",
            "content": "Remember this fact.",
            "rationale": "It came from the indexed source.",
            "source_document_id": document["id"],
            "source_chunk_id": document["chunks"][0]["id"],
        },
    ).json()
    approved = source_client.post(
        f"/v1/memory/proposals/{proposal['id']}/approve"
    ).json()
    assert source_client.delete(f"/v1/documents/{document['id']}").status_code == 409
    assert source_client.delete(
        f"/v1/documents/{document['id']}?detach_memory_sources=true"
    ).status_code == 204

    from humanity_os.memory import MemoryStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    export_path = tmp_path / "source-detached.json"
    export_path.write_text(
        json.dumps(
            KnowledgeStore(source_db).export_workspace(
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=OWNER_PRINCIPAL_ID,
            )
        ),
        encoding="utf-8",
    )
    target_db = tmp_path / "target-detached.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    count = KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "source-detached-safety.sqlite3"
    )

    target_store = KnowledgeStore(target_db)
    assert count == 1
    assert target_store.get(
        private["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert target_store.get(
        private["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:not-the-author",
    ) is None
    imported_memory = MemoryStore(target_db).get_memory(
        approved["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert imported_memory["source_document_id"] is None
    detached = [
        event for event in MemoryStore(target_db).list_events(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ) if event["event_type"] == "source_detached"
    ]
    assert len(detached) == 1
    assert detached[0]["actor"] == "system"


def test_portable_workspace_import_rejects_tampering_before_replacement(tmp_path):
    source_db = tmp_path / "source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    source_client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Original", "content": "Untampered"},
    )
    document = KnowledgeStore(source_db).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    document["tables"]["knowledge"][0]["payload"] = "{}"
    export_path = tmp_path / "tampered.json"
    export_path.write_text(json.dumps(document), encoding="utf-8")

    target_db = tmp_path / "target.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    target_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Keep me", "content": "Target intact"},
    )

    with pytest.raises(ValueError, match="integrity"):
        KnowledgeStore(target_db).import_workspace(export_path, tmp_path / "safety.sqlite3")
    assert KnowledgeStore(target_db).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0].title == "Keep me"
    assert not (tmp_path / "safety.sqlite3").exists()


def test_workspace_deletion_rejects_safety_backup_on_sqlite_sidecar(tmp_path, monkeypatch):
    database = tmp_path / "active.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Keep", "content": "Do not lose this"},
    ).status_code == 201

    monkeypatch.setenv("HUMANITY_OS_DB", str(database))
    monkeypatch.setattr(
        "sys.argv",
        [
            "humanity-os",
            "--delete-workspace",
            "--safety-backup",
            str(database) + "-journal",
            "--confirm-delete",
        ],
    )
    with pytest.raises(SystemExit):
        main()

    assert database.exists()
    assert KnowledgeStore(database).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0].title == "Keep"
    assert not Path(str(database) + "-journal").exists()


def test_portable_import_rejects_safety_backup_on_sqlite_sidecar(tmp_path):
    source_db = tmp_path / "source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    source_client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Source", "content": "Portable"},
    )
    export_path = tmp_path / "workspace.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source_db).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)), encoding="utf-8"
    )

    target_db = tmp_path / "target.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    target_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Target", "content": "Preserve"},
    )

    with pytest.raises(ValueError, match="SQLite sidecars"):
        KnowledgeStore(target_db).import_workspace(
            export_path, str(target_db) + "-wal"
        )
    assert KnowledgeStore(target_db).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0].title == "Target"


def test_workspace_export_fails_closed_on_unversioned_table_schema_change(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    KnowledgeStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE knowledge ADD COLUMN future_secret TEXT")

    with pytest.raises(ValueError, match="Unsupported knowledge schema"):
        KnowledgeStore(database).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)



def test_cli_backup_and_verify_backup_round_trip(tmp_path, monkeypatch, capsys):
    database = tmp_path / "active.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Backup target", "content": "Snapshot me"},
    ).status_code == 201

    backup = tmp_path / "manual-backup.sqlite3"
    monkeypatch.setenv("HUMANITY_OS_DB", str(database))
    monkeypatch.setattr("sys.argv", ["humanity-os", "--backup-to", str(backup)])
    main()
    assert backup.exists()
    assert KnowledgeStore.verify_backup(backup) == 1
    assert "Backup created:" in capsys.readouterr().out

    monkeypatch.setattr("sys.argv", ["humanity-os", "--verify-backup", str(backup)])
    main()
    assert "Backup verified: 1 knowledge records" in capsys.readouterr().out


def test_cli_restore_creates_verified_pre_restore_backup_and_replaces_database(
    tmp_path, monkeypatch, capsys
):
    database = tmp_path / "active.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Known good", "content": "Restore this"},
    ).status_code == 201

    known_good = tmp_path / "known-good.sqlite3"
    monkeypatch.setenv("HUMANITY_OS_DB", str(database))
    monkeypatch.setattr("sys.argv", ["humanity-os", "--backup-to", str(known_good)])
    main()

    assert client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Later data", "content": "Safety copy"},
    ).status_code == 201
    safety_backup = tmp_path / "pre-restore.sqlite3"
    monkeypatch.setattr(
        "sys.argv",
        [
            "humanity-os",
            "--restore-from",
            str(known_good),
            "--safety-backup",
            str(safety_backup),
            "--confirm-restore",
        ],
    )
    main()

    restored = KnowledgeStore(database)
    assert [record.title for record in restored.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == ["Known good"]
    assert KnowledgeStore.verify_backup(safety_backup) == 2
    output = capsys.readouterr().out
    assert "Restore completed: 1 knowledge records" in output
    assert "Pre-restore safety backup:" in output



def test_restore_rejects_corrupt_backup_without_touching_active_database(tmp_path):
    database = tmp_path / "active.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Keep active", "content": "Do not replace"},
    ).status_code == 201

    corrupt_backup = tmp_path / "corrupt.sqlite3"
    corrupt_backup.write_bytes(b"not a SQLite database")
    safety_backup = tmp_path / "pre-restore.sqlite3"

    with pytest.raises(sqlite3.DatabaseError):
        KnowledgeStore(database).restore(corrupt_backup, safety_backup)

    assert [record.title for record in KnowledgeStore(database).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == ["Keep active"]
    assert not safety_backup.exists()


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_restore_rejects_safety_backup_on_active_database_or_sidecar(
    tmp_path, suffix
):
    database = tmp_path / "active.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Preserve", "content": "Active state"},
    ).status_code == 201
    source = tmp_path / "restore-source.sqlite3"
    KnowledgeStore(database).backup(source)

    with pytest.raises(ValueError, match="active database and SQLite sidecars"):
        KnowledgeStore(database).restore(source, str(database) + suffix)

    assert KnowledgeStore(database).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0].title == "Preserve"
    if suffix:
        assert not Path(str(database) + suffix).exists()
    else:
        assert database.is_file()


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_backup_rejects_destination_on_active_database_or_sidecar(tmp_path, suffix):
    database = tmp_path / "active.sqlite3"
    store = KnowledgeStore(database)
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    store.create(
        KnowledgeRecord(
            kind="concept", title="Protect active database", content="Do not overwrite", visibility="workspace"
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    with pytest.raises(ValueError, match="active database and SQLite sidecars"):
        store.backup(str(database) + suffix)

    assert store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0].title == "Protect active database"


def test_authenticated_owner_journey_covers_workspace_and_portability(tmp_path):
    """Exercise the complete local owner journey through the real ASGI boundary."""
    from humanity_os.auth import AuthStore

    database = tmp_path / "owner-journey.sqlite3"
    AuthStore(database).set_owner_password("correct horse battery staple")
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))

    assert client.get("/v1/knowledge").status_code == 401
    login = client.post("/auth/login", json={"password": "correct horse battery staple"})
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]
    assert client.cookies.get("humanity_session")
    headers = {"X-CSRF-Token": csrf}

    note = client.post(
        "/v1/knowledge",
        headers=headers,
        json={
            "kind": "observation",
            "title": "Owner journey note",
            "content": "Keep the workspace local and under owner control.",
            "visibility": "private",
        },
    )
    assert note.status_code == 201
    assert note.json()["visibility"] == "private"

    document = client.post(
        "/v1/documents",
        headers=headers,
        json={
            "filename": "observatory.txt",
            "content": (
                "The observatory archive states that the blue lantern was installed "
                "in Kyiv in 2024 as part of the north entrance restoration."
            ),
        },
    )
    assert document.status_code == 201
    source_document = document.json()
    source_chunk = source_document["chunks"][0]

    context = client.post(
        "/v1/answers/context",
        headers=headers,
        json={"query": "blue lantern Kyiv", "max_chunks": 3, "max_context_chars": 2000},
    )
    assert context.status_code == 200
    packet = context.json()
    assert packet["status"] == "context_only"
    assert packet["sources"]
    assert packet["sources"][0]["document_id"] == source_document["id"]
    assert packet["manifest_sha256"]

    proposal = client.post(
        "/v1/memory/proposals",
        headers=headers,
        json={
            "title": "Blue lantern installation",
            "content": "The observatory archive records the blue lantern installation in Kyiv in 2024.",
            "rationale": "A durable fact explicitly selected by the owner.",
            "source_document_id": source_document["id"],
            "source_chunk_id": source_chunk["id"],
        },
    )
    assert proposal.status_code == 201
    proposal_id = proposal.json()["id"]
    assert proposal.json()["status"] == "pending_review"
    assert client.get("/v1/memories").json()["items"] == []

    approved = client.post(
        f"/v1/memory/proposals/{proposal_id}/approve", headers=headers
    )
    assert approved.status_code == 201
    memory_id = approved.json()["id"]
    assert approved.json()["status"] == "active"

    archived = client.post(f"/v1/memories/{memory_id}/archive", headers=headers)
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    restored = client.post(f"/v1/memories/{memory_id}/restore", headers=headers)
    assert restored.status_code == 200
    assert restored.json()["status"] == "active"

    capabilities = client.get("/v1/models/capabilities")
    assert capabilities.status_code == 200
    assert capabilities.json()["provider_configured"] is False
    no_provider = client.post(
        "/v1/documents/answer",
        headers=headers,
        json={"query": "blue lantern Kyiv", "allow_provider_processing": True},
    )
    assert no_provider.status_code == 503

    exported = client.get("/v1/workspace/export")
    assert exported.status_code == 200
    assert exported.headers["cache-control"] == "no-store"
    workspace = exported.json()
    assert workspace["schema_version"] == "1.5.0"
    assert len(workspace["tables"]["knowledge"]) == 1
    assert len(workspace["tables"]["documents"]) == 1
    assert len(workspace["tables"]["document_sources"]) == 0
    assert len(workspace["tables"]["memory_proposals"]) == 1
    assert len(workspace["tables"]["memory_items"]) == 1
    assert {event["event_type"] for event in workspace["tables"]["memory_events"]} >= {
        "proposal_created",
        "proposal_approved",
        "memory_archived",
        "memory_restored",
    }
    exported_text = json.dumps(workspace, ensure_ascii=False)
    assert "correct horse battery staple" not in exported_text
    assert csrf not in exported_text
    assert client.cookies.get("humanity_session") not in exported_text
    assert "owner_identity" not in workspace["tables"]
    assert "auth_sessions" not in workspace["tables"]
    assert "auth_login_limits" not in workspace["tables"]

    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/v1/knowledge").status_code == 401

def test_knowledge_read_methods_reject_explicit_null_workspace_before_database_access(
    tmp_path, monkeypatch
):
    store = KnowledgeStore(tmp_path / "null-read-scope.sqlite3")

    def unexpected_connect():
        raise AssertionError("database access must not occur without workspace scope")

    monkeypatch.setattr(store, "_connect", unexpected_connect)
    operations = [
        lambda: store.get("missing", workspace_id=None),
        lambda: store.list(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID),
        lambda: store.list_revisions("missing", workspace_id=None),
        lambda: store.get_conflict("missing", workspace_id=None),
        lambda: store.list_conflicts(workspace_id=None),
        lambda: store.get_decision("missing", workspace_id=None),
        lambda: store.list_decisions(workspace_id=None),
    ]
    for operation in operations:
        with pytest.raises(ValueError, match="explicit workspace scope"):
            operation()

    omitted_scope_operations = [
        lambda: store.list_revisions("missing"),
        lambda: store.get_conflict("missing"),
        lambda: store.list_conflicts(),
        lambda: store.get_decision("missing"),
        lambda: store.list_decisions(),
        lambda: store.get("missing"),
        lambda: store.list(principal_id=OWNER_PRINCIPAL_ID),
    ]
    for operation in omitted_scope_operations:
        with pytest.raises(TypeError, match="workspace_id"):
            operation()


def test_knowledge_read_methods_require_explicit_workspace_scope(tmp_path):
    import sqlite3

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    app = create_app(str(tmp_path / "default-read-scope.sqlite3"))
    store = app.state.knowledge_store
    owner_record = KnowledgeRecord(
        kind="observation", title="Owner record", content="Visible in the default scope"
    )
    other_record = KnowledgeRecord(
        kind="observation", title="Other workspace record", content="Must stay isolated"
    )
    now = other_record.created_at.isoformat()
    with sqlite3.connect(store.database_path) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES ('workspace:other', 'other', 'Other workspace', 'shared',
                         'workspace', ?, ?)""",
            (OWNER_PRINCIPAL_ID, now),
        )
    store.create(owner_record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    store.create(other_record, workspace_id="workspace:other", actor_id=OWNER_PRINCIPAL_ID)

    assert store.get(owner_record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) is not None
    assert store.get(other_record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) is None
    assert [record.id for record in store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [owner_record.id]

def test_knowledge_export_fails_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "knowledge-export-no-authorship.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Private export guard",
            "content": "Must not be exposed without authorship metadata.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    store = app.state.knowledge_store
    record_id = created.json()["id"]
    assert store.get(
        record_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.list_revisions(
        record_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.update(
        KnowledgeRecord(
            id=record_id,
            kind="observation",
            title="Attempted private update",
            content="Must not be exposed.",
            visibility="private",
        ),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.delete(
        record_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is False

    response = client.get("/v1/knowledge/export")
    assert response.status_code == 403
    assert "requires the resource authorship registry" in response.json()["detail"]

def test_workspace_export_fails_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "workspace-export-no-authorship.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Private workspace export guard",
            "content": "Must not be exported without authorship metadata.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    response = client.get("/v1/workspace/export")
    assert response.status_code == 403
    assert "requires the resource authorship registry" in response.json()["detail"]


def test_workspace_export_fails_closed_when_private_knowledge_authorship_row_is_missing(
    tmp_path,
):
    database = tmp_path / "workspace-export-missing-authorship-row.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Missing authorship row guard",
            "content": "A missing row must not make private content exportable.",
            "visibility": "private",
        },
    )
    assert created.status_code == 201
    record_id = created.json()["id"]

    with sqlite3.connect(database) as connection:
        deleted = connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record_id,),
        )
        assert deleted.rowcount == 1

    response = client.get("/v1/workspace/export")
    assert response.status_code == 403
    assert "requires complete resource authorship metadata" in response.json()["detail"]
