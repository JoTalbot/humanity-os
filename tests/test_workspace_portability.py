import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.cli import main
from humanity_os.models import KnowledgeRecord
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
    assert document["schema_version"] == "1.6.0"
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
        json.dumps(KnowledgeStore(source_db).export_workspace(), ensure_ascii=False),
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
    assert imported.get(created["id"]).content == "Updated"
    assert [item.revision for item in imported.list_revisions(created["id"])] == [2, 1]
    assert imported.list()[0].title == "Portable v2"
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

    export_path = tmp_path / "source-detached.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source_db).export_workspace()), encoding="utf-8"
    )
    target_db = tmp_path / "target-detached.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    count = KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "source-detached-safety.sqlite3"
    )

    from humanity_os.memory import MemoryStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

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
        approved["id"], workspace_id=OWNER_WORKSPACE_ID
    )
    assert imported_memory["source_document_id"] is None
    detached = [
        event for event in MemoryStore(target_db).list_events(
            workspace_id=OWNER_WORKSPACE_ID
        ) if event["event_type"] == "source_detached"
    ]
    assert len(detached) == 1
    assert detached[0]["actor"] == "system"

    # Import regenerates local authorship instead of trusting source identity IDs.
    # The destination owner becomes the sole author of imported personal-private
    # memory history; another active workspace member must not inherit access.
    reader_id = "principal:portable-memory-import-reader"
    with sqlite3.connect(target_db) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Portable Import Reader', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (reader_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:portable-memory-import-reader',
                   'workspace:local-owner', ?, 'editor', 'active',
                   '2026-12-15T00:00:00+00:00'
               )""",
            (reader_id,),
        )

    memory_store = MemoryStore(target_db)
    imported_proposal = memory_store.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert imported_proposal is not None
    assert memory_store.get_memory(
        approved["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    imported_events = memory_store.list_events(
        proposal_id=proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert {event["event_type"] for event in imported_events} >= {
        "proposal_created", "proposal_approved", "source_detached"
    }

    assert memory_store.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) is None
    assert memory_store.get_memory(
        approved["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) is None
    assert memory_store.list_events(
        proposal_id=proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) == []
    assert memory_store.list_events(
        memory_id=approved["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) == []

    expected_authorship = {
        ("memory_proposals", proposal["id"]),
        ("memory_items", approved["id"]),
        *(("memory_events", event["id"]) for event in imported_events),
    }
    with sqlite3.connect(target_db) as connection:
        actual_authorship = {
            (row[0], row[1])
            for row in connection.execute(
                """SELECT resource_type, resource_id
                   FROM resource_authorship
                   WHERE resource_type IN (
                       'memory_proposals', 'memory_items', 'memory_events'
                   )
                     AND actor_kind = 'human'
                     AND actor_id = ?
                     AND visibility = 'personal_private'""",
                (OWNER_PRINCIPAL_ID,),
            )
        }
    assert expected_authorship <= actual_authorship


def test_portable_workspace_import_rejects_tampering_before_replacement(tmp_path):
    source_db = tmp_path / "source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    source_client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Original", "content": "Untampered"},
    )
    document = KnowledgeStore(source_db).export_workspace()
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
    assert KnowledgeStore(target_db).list()[0].title == "Keep me"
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
    assert KnowledgeStore(database).list()[0].title == "Keep"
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
        json.dumps(KnowledgeStore(source_db).export_workspace()), encoding="utf-8"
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
    assert KnowledgeStore(target_db).list()[0].title == "Target"


def test_workspace_export_fails_closed_on_unversioned_table_schema_change(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    KnowledgeStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE knowledge ADD COLUMN future_secret TEXT")

    with pytest.raises(ValueError, match="Unsupported knowledge schema"):
        KnowledgeStore(database).export_workspace()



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
    assert [record.title for record in restored.list()] == ["Known good"]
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

    assert [record.title for record in KnowledgeStore(database).list()] == ["Keep active"]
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

    assert KnowledgeStore(database).list()[0].title == "Preserve"
    if suffix:
        assert not Path(str(database) + suffix).exists()
    else:
        assert database.is_file()


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_backup_rejects_destination_on_active_database_or_sidecar(tmp_path, suffix):
    database = tmp_path / "active.sqlite3"
    store = KnowledgeStore(database)
    store.create(
        KnowledgeRecord(
            kind="concept", title="Protect active database", content="Do not overwrite"
        )
    )

    with pytest.raises(ValueError, match="active database and SQLite sidecars"):
        store.backup(str(database) + suffix)

    assert store.list()[0].title == "Protect active database"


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
    assert workspace["schema_version"] == "1.6.0"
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

def test_portable_import_rejects_foreign_workspace_scope_injected_into_all_populated_rows(tmp_path):
    source_db = tmp_path / "foreign-scope-source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    source_client.post(
        "/v1/knowledge",
        json={"kind": "concept", "title": "Portable row", "content": "No scope reassignment"},
    )
    source_document = source_client.post(
        "/v1/documents",
        json={"filename": "scope.md", "content": "Nested document content"},
    )
    assert source_document.status_code == 201
    proposal = source_client.post(
        "/v1/memory/proposals",
        json={
            "title": "Portable memory",
            "content": "A portable memory record.",
            "rationale": "Import scope regression.",
        },
    )
    assert proposal.status_code == 201
    document = KnowledgeStore(source_db).export_workspace()
    populated_rows = [
        row
        for rows in document["tables"].values()
        for row in rows
    ]
    assert len(populated_rows) >= 5
    # Portable rows omit local workspace IDs. Re-signing the document must
    # not make caller-injected scope fields acceptable in any populated table.
    for row in populated_rows:
        row["workspace_id"] = "workspace:attacker"
    unsigned = {key: value for key, value in document.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    document["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path = tmp_path / "foreign-scope.json"
    export_path.write_text(json.dumps(document), encoding="utf-8")

    target_db = tmp_path / "foreign-scope-target.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    target_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Preserve target", "content": "Untouched"},
    )
    safety_backup = tmp_path / "foreign-scope-safety.sqlite3"

    with pytest.raises(ValueError, match="Invalid row shape"):
        KnowledgeStore(target_db).import_workspace(export_path, safety_backup)

    assert [record.title for record in KnowledgeStore(target_db).list()] == [
        "Preserve target"
    ]
    assert not safety_backup.exists()


def test_portable_import_rejects_references_to_missing_claims_before_replacement(tmp_path):
    source_db = tmp_path / "broken-relation-source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))

    claim_ids = []
    for title in ("Source claim", "Target claim"):
        knowledge = source_client.post(
            "/v1/knowledge",
            json={"kind": "claim", "title": title, "content": f"{title} content."},
        )
        assert knowledge.status_code == 201, knowledge.text
        claim = source_client.post(
            "/v1/claims",
            json={"knowledge_id": knowledge.json()["id"], "statement": title},
        )
        assert claim.status_code == 201, claim.text
        claim_ids.append(claim.json()["id"])

    relation = source_client.post("/v1/claim-relations", json={
        "source_claim_id": claim_ids[0],
        "target_claim_id": claim_ids[1],
        "relation": "supports",
        "rationale": "A relation for foreign-key validation.",
    })
    assert relation.status_code == 201, relation.text

    document = KnowledgeStore(source_db).export_workspace()
    document["tables"]["claim_relations"][0]["target_claim_id"] = "claim:missing-target"
    unsigned = {key: value for key, value in document.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    document["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path = tmp_path / "broken-claim-relation.json"
    export_path.write_text(json.dumps(document), encoding="utf-8")

    target_db = tmp_path / "broken-relation-target.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    preserved = target_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Preserve target", "content": "Untouched."},
    )
    assert preserved.status_code == 201
    safety_backup = tmp_path / "broken-relation-safety.sqlite3"

    with pytest.raises(sqlite3.IntegrityError, match="cross-workspace relationship denied"):
        KnowledgeStore(target_db).import_workspace(export_path, safety_backup)

    assert [record.title for record in KnowledgeStore(target_db).list()] == [
        "Preserve target"
    ]
    assert not safety_backup.exists()


def test_portable_import_rejects_malformed_rows_in_every_exported_table_before_replacement(tmp_path):
    source_db = tmp_path / "malformed-matrix-source.sqlite3"
    create_app(str(source_db), allow_unauthenticated_local=True)
    portable = KnowledgeStore(source_db).export_workspace()
    table_names = tuple(portable["tables"])
    assert len(table_names) >= 18

    target_db = tmp_path / "malformed-matrix-target.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    created = target_client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Preserve before malformed import",
            "content": "The active database must remain untouched.",
        },
    )
    assert created.status_code == 201
    safety_backup = tmp_path / "malformed-matrix-safety.sqlite3"

    for table_name in table_names:
        candidate = json.loads(json.dumps(portable))
        candidate["tables"][table_name].append({})
        unsigned = {key: value for key, value in candidate.items() if key != "integrity"}
        canonical = json.dumps(
            unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        candidate["integrity"]["canonical_document_sha256"] = hashlib.sha256(
            canonical
        ).hexdigest()
        export_path = tmp_path / f"malformed-{table_name}.json"
        export_path.write_text(json.dumps(candidate), encoding="utf-8")

        with pytest.raises((ValueError, TypeError, sqlite3.Error)):
            KnowledgeStore(target_db).import_workspace(export_path, safety_backup)

        assert KnowledgeStore(target_db).get(created.json()["id"]) is not None, table_name
        assert not safety_backup.exists(), table_name

@pytest.mark.parametrize(
    ("locator_update", "case_name"),
    [
        ({"start_offset": -1}, "negative-offset"),
        ({"start_offset": True}, "boolean-start-offset"),
        ({"end_offset": False}, "boolean-end-offset"),
        ({"kind": "untrusted_locator"}, "unsupported-kind"),
        ({"end_offset": 10_000}, "out-of-range"),
        ({"page": 0}, "zero-page"),
        ({"page": True}, "boolean-page"),
        ({"page": 2}, "page-beyond-source"),
    ],
)
def test_import_rejects_adversarial_source_locators_before_target_replacement(
    tmp_path, monkeypatch, locator_update, case_name
):
    from humanity_os import documents as document_module
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    source_db = tmp_path / f"locator-source-{case_name}.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_bytes = b"portable source bytes"
    extracted_text = "Trusted extracted source text."
    monkeypatch.setattr(
        document_module,
        "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: ParsedDocument(
            filename=filename,
            media_type="application/pdf",
            text=extracted_text,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="test-parser",
            parser_version=PARSER_VERSION,
            page_count=1,
            source_locators=[{
                "kind": "pdf_page",
                "page": 1,
                "start_offset": 0,
                "end_offset": len(extracted_text),
            }],
        ),
    )
    source_app.state.document_store.create_binary(
        "source.pdf", source_bytes, "application/pdf"
    )
    portable = KnowledgeStore(source_db).export_workspace()
    assert len(portable["tables"]["document_sources"]) == 1
    source_row = portable["tables"]["document_sources"][0]
    locators = json.loads(source_row["source_locators_json"])
    locators[0].update(locator_update)
    source_row["source_locators_json"] = json.dumps(locators)

    unsigned = {key: value for key, value in portable.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    portable["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path = tmp_path / f"malformed-locator-{case_name}.json"
    export_path.write_text(json.dumps(portable), encoding="utf-8")

    target_db = tmp_path / f"locator-target-{case_name}.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    preserved = target_client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Preserve target",
            "content": "Malformed source provenance must not replace this database.",
        },
    )
    assert preserved.status_code == 201
    safety_backup = tmp_path / f"locator-safety-{case_name}.sqlite3"

    with pytest.raises(ValueError, match="Document source locator"):
        KnowledgeStore(target_db).import_workspace(export_path, safety_backup)

    assert [item.title for item in KnowledgeStore(target_db).list()] == [
        "Preserve target"
    ]
    assert not safety_backup.exists()


@pytest.mark.parametrize(
    ("locator", "media_type", "case_name"),
    [
        (
            {"kind": "docx_paragraph", "paragraph": True,
             "start_offset": 0, "end_offset": 4},
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "boolean-paragraph-index",
        ),
        (
            {"kind": "docx_paragraph", "paragraph": -1,
             "start_offset": 0, "end_offset": 4},
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "negative-paragraph-index",
        ),
        (
            {"kind": "docx_table_row", "table": True, "row": 0,
             "cells": [{"cell": 0, "text": "Cell"}],
             "start_offset": 0, "end_offset": 4},
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "boolean-table-index",
        ),
        (
            {"kind": "docx_table_row", "table": 0, "row": 0,
             "cells": [{"cell": True, "text": "Cell"}],
             "start_offset": 0, "end_offset": 4},
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "boolean-cell-index",
        ),
        (
            {"kind": "docx_table_row", "table": 0, "row": 0,
             "cells": [{"cell": 0, "text": 7}],
             "start_offset": 0, "end_offset": 4},
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "non-text-cell",
        ),
    ],
)
def test_import_rejects_malformed_docx_source_locators_before_target_replacement(
    tmp_path, monkeypatch, locator, media_type, case_name
):
    from humanity_os import documents as document_module
    from humanity_os.document_parsers import PARSER_VERSION, ParsedDocument

    source_db = tmp_path / f"docx-locator-source-{case_name}.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_bytes = b"portable DOCX source bytes"
    extracted_text = "Cell"
    monkeypatch.setattr(
        document_module,
        "parse_document_isolated",
        lambda filename, data, *, ocr_enabled=False: ParsedDocument(
            filename=filename,
            media_type=media_type,
            text=extracted_text,
            source_sha256=hashlib.sha256(data).hexdigest(),
            parser="test-parser",
            parser_version=PARSER_VERSION,
            source_locators=[locator],
        ),
    )
    source_app.state.document_store.create_binary(
        "source.docx", source_bytes, media_type
    )
    portable = KnowledgeStore(source_db).export_workspace()
    source_row = portable["tables"]["document_sources"][0]
    source_row["source_locators_json"] = json.dumps([locator])
    unsigned = {key: value for key, value in portable.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    portable["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path = tmp_path / f"malformed-docx-locator-{case_name}.json"
    export_path.write_text(json.dumps(portable), encoding="utf-8")

    target_db = tmp_path / f"docx-locator-target-{case_name}.sqlite3"
    target_app = create_app(str(target_db), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    preserved = target_client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Preserve target",
            "content": "Malformed DOCX provenance must not replace this database.",
        },
    )
    assert preserved.status_code == 201
    safety_backup = tmp_path / f"docx-locator-safety-{case_name}.sqlite3"

    with pytest.raises(ValueError, match="Document source locator"):
        KnowledgeStore(target_db).import_workspace(export_path, safety_backup)

    assert KnowledgeStore(target_db).get(preserved.json()["id"]) is not None
    assert not safety_backup.exists()


@pytest.mark.parametrize(
    ("table_name", "field_name", "value"),
    [
        ("documents", "character_count", True),
        ("documents", "chunk_count", True),
        ("document_chunks", "ordinal", False),
        ("document_chunks", "start_offset", False),
        ("document_chunks", "end_offset", True),
    ],
)
def test_portable_import_rejects_boolean_document_and_chunk_integers_before_replacement(
    tmp_path, table_name, field_name, value
):
    source_db = tmp_path / f"boolean-{table_name}-{field_name}-source.sqlite3"
    source_client = TestClient(
        create_app(str(source_db), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    created = source_client.post(
        "/v1/documents", json={"filename": "one.txt", "content": "A"}
    )
    assert created.status_code == 201, created.text

    portable = KnowledgeStore(source_db).export_workspace()
    rows = portable["tables"][table_name]
    assert len(rows) == 1
    row = rows[0]
    row[field_name] = value
    if table_name == "document_chunks":
        document_id = row["document_id"]
        row["id"] = hashlib.sha256(
            f"{document_id}:{row['ordinal']}:{row['start_offset']}:{row['end_offset']}:{row['content_hash']}".encode()
        ).hexdigest()

    unsigned = {key: item for key, item in portable.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    portable["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path = tmp_path / f"boolean-{table_name}-{field_name}.json"
    export_path.write_text(json.dumps(portable), encoding="utf-8")

    target_db = tmp_path / f"boolean-{table_name}-{field_name}-target.sqlite3"
    target_client = TestClient(
        create_app(str(target_db), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    preserved = target_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Preserve", "content": "Keep target data"},
    )
    assert preserved.status_code == 201
    safety_backup = tmp_path / f"boolean-{table_name}-{field_name}-safety.sqlite3"

    with pytest.raises(ValueError):
        KnowledgeStore(target_db).import_workspace(export_path, safety_backup)

    assert KnowledgeStore(target_db).get(preserved.json()["id"]) is not None
    assert not safety_backup.exists()



def test_portable_audit_principal_and_subject_are_redacted(tmp_path):
    from humanity_os.auth import AuthStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    source_db = tmp_path / "audit-principal-source.sqlite3"
    create_app(str(source_db), allow_unauthenticated_local=True)
    source_auth = AuthStore(source_db)
    source_auth.record_audit_event(
        "principal_scoped_action",
        "principal:source-only",
        principal_id="principal:source-only",
    )

    exported = KnowledgeStore(source_db).export_workspace()
    assert exported["schema_version"] == "1.6.0"
    assert exported["tables"]["auth_audit_events"][0]["principal_id"] is None
    assert exported["tables"]["auth_audit_events"][0]["subject"] is None
    assert "principal:source-only" not in json.dumps(exported)

    export_path = tmp_path / "audit-principal-export.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")
    target_db = tmp_path / "audit-principal-target.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "audit-principal-target-safety.sqlite3"
    )

    imported_events = AuthStore(target_db).list_audit_events()
    imported = next(
        event for event in imported_events
        if event["event_type"] == "principal_scoped_action"
    )
    assert imported["principal_id"] is None
    assert imported["subject"] is None
    assert imported["principal_id"] != OWNER_PRINCIPAL_ID


def test_legacy_portable_import_redacts_source_audit_identity(tmp_path):
    from humanity_os.auth import AuthStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    source_db = tmp_path / "legacy-audit-source.sqlite3"
    create_app(str(source_db), allow_unauthenticated_local=True)
    AuthStore(source_db).record_audit_event(
        "legacy_principal_scoped_action",
        "principal:legacy-source-only",
        principal_id="principal:legacy-source-only",
    )

    # Model a valid 1.5.0 archive created before exports began redacting both
    # local identity fields. Re-sign it so import exercises compatibility logic,
    # not the integrity-failure path.
    legacy = KnowledgeStore(source_db).export_workspace()
    legacy["schema_version"] = "1.5.0"
    legacy_event = next(
        row for row in legacy["tables"]["auth_audit_events"]
        if row["event_type"] == "legacy_principal_scoped_action"
    )
    legacy_event["principal_id"] = "principal:legacy-source-only"
    legacy_event["subject"] = "principal:legacy-source-only"
    unsigned = {key: value for key, value in legacy.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    legacy["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()

    export_path = tmp_path / "legacy-audit-export.json"
    export_path.write_text(json.dumps(legacy), encoding="utf-8")
    target_db = tmp_path / "legacy-audit-target.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "legacy-audit-target-safety.sqlite3"
    )

    imported = next(
        event for event in AuthStore(target_db).list_audit_events()
        if event["event_type"] == "legacy_principal_scoped_action"
    )
    assert imported["principal_id"] is None
    assert imported["subject"] is None
    assert imported["principal_id"] != OWNER_PRINCIPAL_ID
