import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app
from humanity_os.cli import main
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


class TestClient(_TestClient):
    """Use an explicit owner session for local workspace API test operations."""

    def __init__(self, app, *, authenticated=True, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)
        if authenticated and not app.state.authentication_enabled:
            token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
            self.cookies.set("humanity_session", token)
            self.headers.update({
                "X-CSRF-Token": csrf,
                "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
            })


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


def test_full_workspace_export_requires_authentication_by_default(tmp_path):
    app = create_app(str(tmp_path / "strict.sqlite3"))
    client = TestClient(app, authenticated=False, client=("127.0.0.1", 50000))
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
    source_app = create_app(str(source_db))
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
    token, csrf = source_app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    source_client.cookies.set("humanity_session", token)
    source_client.headers.update({"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID})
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
    source_app = create_app(str(source_db))
    source_client = TestClient(source_app, client=("127.0.0.1", 50000))
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
    token, csrf = source_app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    source_client.cookies.set("humanity_session", token)
    source_client.headers.update({"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID})
    private = source_client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Private import", "content": "Keep private"},
    ).json()
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    shared = KnowledgeRecord(
        kind="observation",
        title="Shared import",
        content="Keep visible to the workspace",
        visibility="shared",
        sources=[{"id": "shared-source", "uri": "https://example.org/shared"}],
        evidence=[{
            "id": "shared-evidence",
            "source_id": "shared-source",
            "relation": "supports",
            "excerpt": "Shared source excerpt",
        }],
    )
    KnowledgeStore(source_db).create(
        shared,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    # Derived resources must inherit the parent knowledge visibility on import.
    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.models import (
        ClaimAssessment,
        ClaimNode,
        ClaimRelation,
        EvidenceAssessment,
    )

    graph = ClaimGraphStore(source_db)
    shared_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=shared.id,
            statement="Shared derived proposition",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    second_shared_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=shared.id,
            statement="Second shared derived proposition",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    shared_relation = graph.create_relation(
        ClaimRelation(
            source_claim_id=shared_claim.id,
            target_claim_id=second_shared_claim.id,
            relation="supports",
            rationale="Shared relation rationale",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    shared_claim_assessment = ClaimAssessmentStore(source_db).create(
        ClaimAssessment(
            claim_id=shared_claim.id,
            classification="fact",
            rationale="Shared claim assessment",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    shared_evidence_assessment = EvidenceAssessmentStore(source_db).create(
        EvidenceAssessment(
            knowledge_id=shared.id,
            source_id="shared-source",
            evidence_id="shared-evidence",
            stance="supports",
            status="assessed",
            method="manual",
            notes="Shared evidence assessment",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    private_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=private["id"],
            statement="Private derived proposition",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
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

    target_store = KnowledgeStore(target_db)
    assert count == 2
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
    with sqlite3.connect(target_db) as connection:
        shared_authorship = connection.execute(
            """SELECT visibility, actor_id FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (shared.id,),
        ).fetchone()
        shared_revision_authorship = connection.execute(
            """SELECT visibility FROM resource_authorship
               WHERE resource_type = 'knowledge_revisions'
                 AND resource_id = ?""",
            (f"{shared.id}:1",),
        ).fetchone()
        derived_authorship = {
            label: connection.execute(
                """SELECT visibility, actor_id FROM resource_authorship
                   WHERE resource_type = ? AND resource_id = ?""",
                (resource_type, resource_id),
            ).fetchone()
            for label, resource_type, resource_id in (
                ("shared_claim", "claims", shared_claim.id),
                ("shared_relation", "claim_relations", shared_relation.id),
                ("shared_claim_assessment", "claim_assessments", shared_claim_assessment.id),
                ("shared_evidence_assessment", "evidence_assessments", shared_evidence_assessment.id),
                ("private_claim", "claims", private_claim.id),
            )
        }
    assert shared_authorship == ("workspace", OWNER_PRINCIPAL_ID)
    assert shared_revision_authorship == ("workspace",)
    assert derived_authorship == {
        "shared_claim": ("workspace", OWNER_PRINCIPAL_ID),
        "shared_relation": ("workspace", OWNER_PRINCIPAL_ID),
        "shared_claim_assessment": ("workspace", OWNER_PRINCIPAL_ID),
        "shared_evidence_assessment": ("workspace", OWNER_PRINCIPAL_ID),
        "private_claim": ("personal_private", OWNER_PRINCIPAL_ID),
    }
    imported_memory = MemoryStore(target_db).get_memory(
        approved["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert imported_memory["source_document_id"] is None
    detached = [
        event for event in MemoryStore(target_db).list_events(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
        ) if event["event_type"] == "source_detached"
    ]
    assert len(detached) == 1
    assert detached[0]["actor"] == "owner"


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
    client = TestClient(app, authenticated=False, client=("127.0.0.1", 50000))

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



def test_workspace_export_excludes_other_members_personal_private_records(tmp_path):
    database = tmp_path / "private-export.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    owner_private = client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Owner private", "content": "Owner secret"},
    ).json()

    other_principal = "principal:workspace-member"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Workspace member', 'active', ?)""",
            (other_principal, "2026-12-16T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:workspace-member",
                "workspace:local-owner",
                other_principal,
                "2026-12-16T00:00:00+00:00",
            ),
        )

    store = KnowledgeStore(database)
    other_private = KnowledgeRecord(
        kind="observation", title="Other private", content="Do not export this"
    )
    other_shared = KnowledgeRecord(
        kind="observation", title="Other shared", content="Shared workspace material",
        visibility="shared",
    )
    store.create(
        other_private, workspace_id="workspace:local-owner", actor_id=other_principal
    )
    store.create(
        other_shared, workspace_id="workspace:local-owner", actor_id=other_principal
    )

    response = client.get("/v1/workspace/export")
    assert response.status_code == 200
    tables = response.json()["tables"]
    exported_ids = {row["id"] for row in tables["knowledge"]}
    assert owner_private["id"] in exported_ids
    assert other_shared.id in exported_ids
    assert other_private.id not in exported_ids
    exported_revision_ids = {
        f"{row['record_id']}:{row['revision']}"
        for row in tables["knowledge_revisions"]
    }
    assert f"{other_private.id}:1" not in exported_revision_ids


def test_workspace_export_excludes_global_authentication_audit_events(tmp_path):
    database = tmp_path / "global-auth-audit.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))

    from humanity_os.auth import AuthStore

    AuthStore(database).record_audit_event(
        "workspace_export_probe", "global-authentication-subject"
    )

    response = client.get("/v1/workspace/export")
    assert response.status_code == 200
    assert response.json()["tables"]["auth_audit_events"] == []
    assert (
        "global authentication audit events that cannot be attributed to one workspace"
        in response.json()["data_policy"]["excluded"]
    )


def test_workspace_import_discards_global_authentication_audit_history(tmp_path):
    source_db = tmp_path / "source-global-audit.sqlite3"
    create_app(str(source_db), allow_unauthenticated_local=True)

    from humanity_os.auth import AuthStore

    AuthStore(source_db).record_audit_event(
        "source_installation_event", "must-not-be-imported"
    )
    export_path = tmp_path / "source-global-audit.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source_db).export_workspace()), encoding="utf-8"
    )
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    # Current exports omit installation-local audit history entirely.
    assert exported["tables"]["auth_audit_events"] == []

    # Older/externally produced bundles may still contain this table. Import
    # must discard it rather than transplant another installation's history.
    exported["tables"]["auth_audit_events"] = [
        {
            "id": 1,
            "occurred_at": "2026-12-17T00:00:00+00:00",
            "event_type": "source_installation_event",
            "subject": "must-not-be-imported",
            "workspace_id": "workspace:local-owner",
            "actor_principal_id": None,
        }
    ]
    # Re-sign the deliberately modified fixture so the test reaches import's
    # audit-history discard path instead of failing the integrity guard first.
    unsigned = {key: value for key, value in exported.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    exported["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target_db = tmp_path / "target-global-audit.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "target-global-audit-safety.sqlite3"
    )

    assert AuthStore(target_db).list_audit_events() == []


def test_workspace_export_filters_private_document_memory_and_agent_resource_trees(tmp_path):
    from humanity_os.agent_runtime import AgentRuntimeStore
    from humanity_os.documents import DocumentStore
    from humanity_os.memory import MemoryStore

    database = tmp_path / "private-resource-trees.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    other_principal = "principal:private-resource-author"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private resource author', 'active', ?)""",
            (other_principal, "2026-12-16T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:private-resource-author",
                "workspace:local-owner",
                other_principal,
                "2026-12-16T00:00:00+00:00",
            ),
        )

    document = DocumentStore(database).create(
        "private-source.txt",
        "Private source text that must not cross the workspace export boundary.",
        workspace_id="workspace:local-owner",
        actor_id=other_principal,
    )
    proposal = MemoryStore(database).create_proposal(
        title="Private memory proposal",
        content="Private proposal content",
        rationale="Private author-only rationale",
        actor="workspace-member",
        workspace_id="workspace:local-owner",
        actor_id=other_principal,
    )
    # Approval by the workspace owner must not transfer private source data
    # into an owner-authored exportable memory item.
    private_memory = MemoryStore(database).approve(
        proposal["id"],
        workspace_id="workspace:local-owner",
        actor_id="principal:local-owner",
    )
    run_id = AgentRuntimeStore(database).start_run(
        "researcher",
        "documents.search",
        "private-input-digest",
        workspace_id="workspace:local-owner",
        principal_id=other_principal,
    )

    # Derived claim/evidence records inherit the source knowledge privacy
    # boundary even when their own authorship rows are workspace-visible.
    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.models import (
        ClaimAssessment,
        ClaimNode,
        ClaimRelation,
        EvidenceAssessment,
        KnowledgeRecord,
    )

    private_record = KnowledgeRecord(
        kind="claim",
        title="Private derived source",
        content="Derived claim and assessment data must remain private.",
        visibility="private",
        sources=[{"id": "private-source", "uri": "https://example.org/private"}],
        evidence=[{
            "id": "private-evidence",
            "source_id": "private-source",
            "relation": "supports",
            "excerpt": "Private excerpt",
        }],
    )
    KnowledgeStore(database).create(
        private_record,
        workspace_id="workspace:local-owner",
        actor_id=other_principal,
    )
    graph = ClaimGraphStore(database)
    private_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=private_record.id,
            statement="Private derived proposition",
            evidence_ids=["private-evidence"],
            actor="owner",
        ),
        workspace_id="workspace:local-owner",
        actor_id="principal:local-owner",
    )
    second_private_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=private_record.id,
            statement="Second private derived proposition",
            actor="owner",
        ),
        workspace_id="workspace:local-owner",
        actor_id="principal:local-owner",
    )
    graph.create_relation(
        ClaimRelation(
            source_claim_id=private_claim.id,
            target_claim_id=second_private_claim.id,
            relation="supports",
            rationale="Private relation rationale",
            actor="owner",
        ),
        workspace_id="workspace:local-owner",
        actor_id="principal:local-owner",
    )
    ClaimAssessmentStore(database).create(
        ClaimAssessment(
            claim_id=private_claim.id,
            classification="hypothesis",
            rationale="Private rationale",
            actor="owner",
        ),
        workspace_id="workspace:local-owner",
        actor_id=other_principal,
    )
    EvidenceAssessmentStore(database).create(
        EvidenceAssessment(
            knowledge_id=private_record.id,
            source_id="private-source",
            evidence_id="private-evidence",
            stance="supports",
            status="assessed",
            method="manual",
            notes="Private assessment",
            actor="owner",
        ),
        workspace_id="workspace:local-owner",
        actor_id=other_principal,
    )

    exported = KnowledgeStore(database).export_workspace(
        "workspace:local-owner", principal_id="principal:owner"
    )["tables"]

    assert document["id"] not in {row["id"] for row in exported["documents"]}
    assert document["id"] not in {row["document_id"] for row in exported["document_chunks"]}
    assert proposal["id"] not in {row["id"] for row in exported["memory_proposals"]}
    assert private_memory["id"] not in {row["id"] for row in exported["memory_items"]}
    assert not any(
        row["proposal_id"] == proposal["id"] or row["memory_id"] == private_memory["id"]
        for row in exported["memory_events"]
    )
    assert run_id not in {row["id"] for row in exported["agent_runs"]}
    assert not any(row["run_id"] == run_id for row in exported["agent_events"])
    assert private_record.id not in {row["id"] for row in exported["knowledge"]}
    assert private_claim.id not in {row["id"] for row in exported["claims"]}
    assert second_private_claim.id not in {row["id"] for row in exported["claims"]}
    assert not any(
        row["source_claim_id"] in {private_claim.id, second_private_claim.id}
        or row["target_claim_id"] in {private_claim.id, second_private_claim.id}
        for row in exported["claim_relations"]
    )
    assert not any(
        row["claim_id"] == private_claim.id for row in exported["claim_assessments"]
    )
    assert not any(
        row["knowledge_id"] == private_record.id for row in exported["evidence_assessments"]
    )



def test_workspace_export_never_includes_records_from_another_workspace(tmp_path):
    database = tmp_path / "cross-workspace-export.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    foreign_principal = "principal:foreign-workspace-owner"
    foreign_workspace = "workspace:foreign"
    timestamp = "2026-12-17T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Foreign workspace owner', 'active', ?)""",
            (foreign_principal, timestamp),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign', 'Foreign workspace', 'shared', 'workspace', ?, ?)""",
            (foreign_workspace, foreign_principal, timestamp),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:foreign-workspace-owner",
                foreign_workspace,
                foreign_principal,
                timestamp,
            ),
        )

    store = KnowledgeStore(database)
    owner_record = KnowledgeRecord(
        kind="observation",
        title="Owner workspace record",
        content="Must stay in the owner workspace export",
        visibility="shared",
    )
    foreign_record = KnowledgeRecord(
        kind="observation",
        title="Foreign workspace record",
        content="Must never cross into the owner workspace export",
        visibility="shared",
    )
    store.create(
        owner_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    store.create(
        foreign_record,
        workspace_id=foreign_workspace,
        actor_id=foreign_principal,
    )

    owner_export = store.export_workspace(
        OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["tables"]
    foreign_export = store.export_workspace(
        foreign_workspace, principal_id=foreign_principal
    )["tables"]

    owner_export_ids = {row["id"] for row in owner_export["knowledge"]}
    foreign_export_ids = {row["id"] for row in foreign_export["knowledge"]}
    assert owner_record.id in owner_export_ids
    assert foreign_record.id not in owner_export_ids
    assert foreign_record.id in foreign_export_ids
    assert owner_record.id not in foreign_export_ids

    owner_revision_ids = {
        row["record_id"] for row in owner_export["knowledge_revisions"]
    }
    foreign_revision_ids = {
        row["record_id"] for row in foreign_export["knowledge_revisions"]
    }
    assert foreign_record.id not in owner_revision_ids
    assert owner_record.id not in foreign_revision_ids


def test_portable_import_rebuilds_private_document_and_memory_authorship(tmp_path):
    from humanity_os.documents import DocumentStore
    from humanity_os.memory import MemoryStore

    source_db = tmp_path / "private-source.sqlite3"
    create_app(str(source_db), allow_unauthenticated_local=True)
    document = DocumentStore(source_db).create(
        "private-import.md",
        "Private document content must remain author-only after portable import.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    memory_store = MemoryStore(source_db)
    proposal = memory_store.create_proposal(
        title="Private imported proposal",
        content="Private memory content",
        rationale="Private memory rationale",
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    memory = memory_store.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    with sqlite3.connect(source_db) as connection:
        memory_event_ids = {
            row[0]
            for row in connection.execute(
                "SELECT id FROM memory_events WHERE proposal_id = ?",
                (proposal["id"],),
            ).fetchall()
        }
    assert memory_event_ids

    export_path = tmp_path / "private-workspace.json"
    export_path.write_text(
        json.dumps(
            KnowledgeStore(source_db).export_workspace(
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=OWNER_PRINCIPAL_ID,
            )
        ),
        encoding="utf-8",
    )

    target_db = tmp_path / "private-target.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "private-target-safety.sqlite3"
    )

    expected_resources = {
        ("documents", document["id"]),
        ("document_chunks", document["chunks"][0]["id"]),
        ("memory_proposals", proposal["id"]),
        ("memory_items", memory["id"]),
        *(("memory_events", event_id) for event_id in memory_event_ids),
    }
    with sqlite3.connect(target_db) as connection:
        rows = connection.execute(
            """SELECT resource_type, resource_id, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE workspace_id = ? AND resource_type IN (
                   'documents', 'document_chunks', 'memory_proposals',
                   'memory_items', 'memory_events'
               )""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()

    imported_authorship = {
        (row[0], row[1]): (row[2], row[3], row[4]) for row in rows
    }
    assert expected_resources.issubset(imported_authorship)
    assert all(
        imported_authorship[resource] == (
            "human", OWNER_PRINCIPAL_ID, "personal_private"
        )
        for resource in expected_resources
    )

    imported_documents = DocumentStore(target_db)
    assert imported_documents.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert imported_documents.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:not-the-author",
    ) is None
    assert imported_documents.search(
        "private document content",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:not-the-author",
    ) == []

    imported_memory = MemoryStore(target_db)
    assert imported_memory.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert imported_memory.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:not-the-author",
    ) is None
    assert imported_memory.get_memory(
        memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert imported_memory.get_memory(
        memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:not-the-author",
    ) is None
    assert imported_memory.list_events(
        proposal_id=proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:not-the-author",
    ) == []
