import json
import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.agent_runtime import AgentRuntimeStore
from humanity_os.app import create_app
from humanity_os.auth import AuthStore
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.documents import DocumentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.memory import MemoryStore
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    ClaimRelation,
    DecisionRecord,
    EvidenceAssessment,
    EvidenceLink,
    KnowledgeConflict,
    KnowledgeRecord,
    KnowledgeSource,
)
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_identity_workspace_migration_bootstraps_local_owner_and_is_idempotent(tmp_path):
    database = tmp_path / "identity.sqlite3"
    auth = AuthStore(database)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        principal = connection.execute(
            "SELECT id, kind, display_name, status FROM principals WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()
        workspace = connection.execute(
            "SELECT id, kind, privacy_mode FROM workspaces WHERE id = ?",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()
        membership = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ).fetchone()
        migrations = connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version"
        ).fetchall()

    assert dict(principal) == {
        "id": OWNER_PRINCIPAL_ID,
        "kind": "human",
        "display_name": "Local owner",
        "status": "active",
    }
    assert dict(workspace) == {
        "id": OWNER_WORKSPACE_ID,
        "kind": "personal",
        "privacy_mode": "private",
    }
    assert dict(membership) == {"role": "owner", "status": "active"}
    assert [(row["version"], row["name"]) for row in migrations] == [
        (1, "identity_and_workspace_primitives"),
        (2, "principal_scoped_credentials"),
        (4, "workspace_capability_grants"),
        (6, "workspace_enrollment"),
        (8, "active_human_owner_guard"),
        (9, "active_human_owner_kind_guard"),
        (10, "active_human_owner_membership_identity_guard"),
        (11, "active_human_owner_revocation_guard"),
        (12, "active_human_owner_delete_guard"),
    ]

    token, _ = auth.create_session()
    AuthStore(database)
    assert auth.validate_session(token) is True

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0] == 8


def test_migration_preserves_owner_credential_and_revokes_unbound_legacy_sessions(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE owner_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO owner_identity(id, password_hash, updated_at)
               VALUES (1, 'existing-argon2-hash', '2026-01-01T00:00:00+00:00')"""
        )
        connection.execute(
            """CREATE TABLE auth_sessions (
                token_hash TEXT PRIMARY KEY,
                csrf_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO auth_sessions(token_hash, csrf_hash, created_at, expires_at)
               VALUES ('legacy-token-hash', 'legacy-csrf-hash',
                       '2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00')"""
        )

    AuthStore(database)

    with sqlite3.connect(database) as connection:
        credential = connection.execute(
            "SELECT password_hash, updated_at FROM owner_identity WHERE id = 1"
        ).fetchone()
        session_count = connection.execute(
            "SELECT COUNT(*) FROM auth_sessions"
        ).fetchone()[0]
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(auth_sessions)")
        }

    assert credential == (
        "existing-argon2-hash",
        "2026-01-01T00:00:00+00:00",
    )
    assert session_count == 0
    assert "principal_id" in columns
    with sqlite3.connect(database) as connection:
        credential = connection.execute(
            """SELECT principal_id, credential_type, credential_hash
               FROM principal_credentials"""
        ).fetchone()
    assert credential == (
        OWNER_PRINCIPAL_ID,
        "password",
        "existing-argon2-hash",
    )


def test_browser_session_is_bound_to_an_active_principal(tmp_path):
    database = tmp_path / "sessions.sqlite3"
    auth = AuthStore(database)
    token, _ = auth.create_session()

    assert auth.resolve_session_principal(token) == OWNER_PRINCIPAL_ID
    assert auth.validate_session(token) is True

    with sqlite3.connect(database) as connection:
        # Suspending this principal is valid only because another active human
        # owner remains; the database guard must not block legitimate rotation.
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:backup-owner', 'human', 'Backup owner',
                       'active', '2026-12-31T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:backup-owner', ?, 'principal:backup-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    assert auth.resolve_session_principal(token) is None
    assert auth.validate_session(token) is False


def test_workspace_must_retain_at_least_one_active_owner(tmp_path):
    database = tmp_path / "owner-guard.sqlite3"
    AuthStore(database)

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="retain an active owner"):
            connection.execute(
                """DELETE FROM workspace_memberships
                   WHERE workspace_id = ? AND principal_id = ?""",
                (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
            )
        with pytest.raises(sqlite3.IntegrityError, match="retain an active owner"):
            connection.execute(
                """UPDATE workspace_memberships SET role = 'admin'
                   WHERE workspace_id = ? AND principal_id = ?""",
                (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
            )


def test_session_creation_rejects_missing_or_suspended_principals(tmp_path):
    database = tmp_path / "principal-session.sqlite3"
    auth = AuthStore(database)

    with pytest.raises(PermissionError, match="active principal"):
        auth.create_session("principal:missing")



def test_authenticated_request_carries_resolved_principal_context(tmp_path):
    database = tmp_path / "request-context.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("a sufficiently long owner password")

    async def principal_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
            "workspace_role": request.state.workspace_role,
        }

    app.add_api_route("/test/principal-context", principal_context, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post(
        "/auth/login", json={"password": "a sufficiently long owner password"}
    )
    assert login.status_code == 200

    response = client.get("/test/principal-context")
    assert response.status_code == 200
    assert response.json() == {
        "principal_id": OWNER_PRINCIPAL_ID,
        "workspace_id": OWNER_WORKSPACE_ID,
        "workspace_role": "owner",
    }



def test_owner_password_rotation_updates_principal_credential_atomically(tmp_path):
    database = tmp_path / "credential-rotation.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("original sufficiently long password")
    token, _ = auth.create_session()

    with sqlite3.connect(database) as connection:
        before = connection.execute(
            """SELECT credential_hash FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()[0]
        mirrored = connection.execute(
            "SELECT password_hash FROM owner_identity WHERE id = 1"
        ).fetchone()[0]
    assert before == mirrored
    assert auth.verify_owner_password("original sufficiently long password") is True

    auth.change_owner_password(
        "original sufficiently long password",
        "replacement sufficiently long password",
    )

    with sqlite3.connect(database) as connection:
        after = connection.execute(
            """SELECT credential_hash FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()[0]
        mirrored = connection.execute(
            "SELECT password_hash FROM owner_identity WHERE id = 1"
        ).fetchone()[0]
    assert after == mirrored
    assert after != before
    assert auth.verify_owner_password("original sufficiently long password") is False
    assert auth.verify_owner_password("replacement sufficiently long password") is True
    assert auth.validate_session(token) is False



def test_revoked_principal_credential_cannot_fall_back_to_legacy_password_mirror(tmp_path):
    database = tmp_path / "revoked-credential.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("active sufficiently long password")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE principal_credentials SET revoked_at = '2026-12-06T00:00:00+00:00'
               WHERE principal_id = ? AND credential_type = 'password'""",
            (OWNER_PRINCIPAL_ID,),
        )

    assert auth.verify_owner_password("active sufficiently long password") is False
    with pytest.raises(PermissionError, match="not configured"):
        auth.change_owner_password(
            "active sufficiently long password",
            "new sufficiently long password",
        )



def test_workspace_migration_backfills_all_domain_tables_and_preserves_legacy_rows(tmp_path):
    database = tmp_path / "workspace-backfill.sqlite3"
    legacy_store = KnowledgeStore(database)
    legacy_record = KnowledgeRecord(
        kind="claim",
        title="Legacy record",
        content="This record predates workspace ownership.",
        visibility="private",
        source_uri="https://example.test/legacy-source",
        sources=[
            KnowledgeSource(
                id="source:workspace-migration",
                uri="https://example.test/legacy-source",
                title="Legacy migration source",
                publisher="Example Archive",
                source_type="primary",
                content_hash="b" * 64,
                independence_group_id="archive:workspace-migration",
                canonical_uri="https://example.test/legacy-source",
            )
        ],
        evidence=[
            EvidenceLink(
                id="evidence:workspace-migration",
                source_id="source:workspace-migration",
                relation="supports",
                excerpt="Preserve this provenance excerpt.",
                locator="page 23",
            )
        ],
    )
    legacy_store.create(legacy_record)
    second_revision = legacy_store.update(
        legacy_record.model_copy(update={"content": "Second legacy snapshot."}),
        change_reason="legacy migration second revision",
    )
    assert second_revision is not None
    current_record = legacy_store.update(
        second_revision.model_copy(update={"content": "Current legacy snapshot."}),
        change_reason="legacy migration third revision",
    )
    assert current_record is not None

    app = create_app(str(database))
    assert app.state.auth_store is not None

    expected_tables = {
        "knowledge",
        "knowledge_revisions",
        "decisions",
        "knowledge_conflicts",
        "evidence_assessments",
        "documents",
        "document_chunks",
        "document_sources",
        "memory_proposals",
        "memory_items",
        "memory_events",
        "agent_runs",
        "agent_events",
        "claims",
        "claim_relations",
        "claim_assessments",
        "reasoning_runs",
        "auth_audit_events",
    }
    with sqlite3.connect(database) as connection:
        for table in expected_tables:
            columns = {
                row[1]: row for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            assert "workspace_id" in columns, table
            assert columns["workspace_id"][3] == 1, table
            assert columns["workspace_id"][4] == "'workspace:local-owner'", table

        migrated = connection.execute(
            "SELECT id, payload, workspace_id FROM knowledge WHERE id = ?",
            (legacy_record.id,),
        ).fetchone()
        revision = connection.execute(
            """SELECT record_id, revision, workspace_id
               FROM knowledge_revisions WHERE record_id = ?""",
            (legacy_record.id,),
        ).fetchone()
        versions = connection.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()[0]

    assert migrated == (
        legacy_record.id,
        current_record.model_dump_json(),
        OWNER_WORKSPACE_ID,
    )
    assert revision == (legacy_record.id, 3, OWNER_WORKSPACE_ID)
    with sqlite3.connect(database) as connection:
        history = connection.execute(
            """SELECT record_id, revision, change_reason, payload, workspace_id
               FROM knowledge_revisions WHERE record_id = ? ORDER BY revision""",
            (legacy_record.id,),
        ).fetchall()
    assert [(row[0], row[1], row[2], row[4]) for row in history] == [
        (legacy_record.id, 1, "record created", OWNER_WORKSPACE_ID),
        (legacy_record.id, 2, "legacy migration second revision", OWNER_WORKSPACE_ID),
        (legacy_record.id, 3, "legacy migration third revision", OWNER_WORKSPACE_ID),
    ]
    snapshots = [json.loads(row[3])["snapshot"] for row in history]
    assert snapshots == [
        json.loads(record.model_dump_json())
        for record in (legacy_record, second_revision, current_record)
    ]
    assert all(
        snapshot["sources"][0]["id"] == "source:workspace-migration"
        and snapshot["evidence"][0]["id"] == "evidence:workspace-migration"
        for snapshot in snapshots
    )
    # Migration 7 adds workspace-leading memory query indexes.
    assert versions == 11


def test_domain_relationships_cannot_cross_workspace_boundaries(tmp_path):
    database = tmp_path / "workspace-boundaries.sqlite3"
    create_app(str(database))

    other_record = KnowledgeRecord(
        kind="claim",
        title="Other workspace record",
        content="This record belongs to another workspace.",
        visibility="private",
    )
    now = other_record.created_at.isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:other', 'other', 'Other workspace', 'shared',
                   'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, ?, ?, ?, 'workspace:other')""",
            (
                other_record.id,
                other_record.visibility,
                now,
                other_record.model_dump_json(),
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="cross-workspace relationship denied"):
            connection.execute(
                """INSERT INTO knowledge_revisions(
                       record_id, revision, actor, change_reason, created_at, payload
                   ) VALUES (?, 1, 'system', 'cross-workspace test', ?, '{}')""",
                (other_record.id, now),
            )
        connection.execute(
            """INSERT INTO documents(
                   id, filename, media_type, content_hash, character_count,
                   chunk_count, status, created_at, content, workspace_id
               ) VALUES (
                   'document:other', 'other.txt', 'text/plain', 'other-document-hash',
                   5, 1, 'ready', ?, 'other', 'workspace:other'
               )""",
            (now,),
        )
        with pytest.raises(sqlite3.IntegrityError, match="cross-workspace relationship denied"):
            connection.execute(
                """INSERT INTO document_chunks(
                       id, document_id, ordinal, start_offset, end_offset,
                       content_hash, content, workspace_id
                   ) VALUES (
                       'chunk:cross', 'document:other', 0, 0, 5,
                       'cross-hash', 'other', ?
                   )""",
                (OWNER_WORKSPACE_ID,),
            )

        connection.execute(
            """INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id)
               VALUES ('claim:other', ?, ?, '{}', 'workspace:other')""",
            (other_record.id, now),
        )
        owner_record = KnowledgeRecord(
            kind="claim", title="Owner record", content="Owner workspace source",
            visibility="private",
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, ?, ?, ?, ?)""",
            (
                owner_record.id, owner_record.visibility, now,
                owner_record.model_dump_json(), OWNER_WORKSPACE_ID,
            ),
        )
        connection.execute(
            """INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id)
               VALUES ('claim:owner', ?, ?, '{}', ?)""",
            (owner_record.id, now, OWNER_WORKSPACE_ID),
        )
        for source_id, target_id, relation_id in (
            ("claim:other", "claim:owner", "relation:cross-source"),
            ("claim:owner", "claim:other", "relation:cross-target"),
        ):
            with pytest.raises(
                sqlite3.IntegrityError, match="cross-workspace relationship denied"
            ):
                connection.execute(
                    """INSERT INTO claim_relations(
                           id, source_claim_id, target_claim_id, relation,
                           created_at, payload, workspace_id
                       ) VALUES (?, ?, ?, 'supports', ?, '{}', ?)""",
                    (relation_id, source_id, target_id, now, OWNER_WORKSPACE_ID),
                )

        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                """INSERT INTO evidence_assessments(
                       id, knowledge_id, source_id, assessed_at, payload, workspace_id
                   ) VALUES ('evidence:cross', ?, 'source:other', ?, '{}', ?)""",
                (other_record.id, now, OWNER_WORKSPACE_ID),
            )

        with pytest.raises(sqlite3.IntegrityError, match="cross-workspace relationship denied"):
            connection.execute(
                """INSERT INTO claim_assessments(
                       id, claim_id, assessed_at, payload, workspace_id
                   ) VALUES ('assessment:cross', 'claim:other', ?, '{}', ?)""",
                (now, OWNER_WORKSPACE_ID),
            )

        connection.execute(
            """INSERT INTO agent_runs(
                   id, agent_id, tool_name, status, started_at, input_digest, workspace_id
               ) VALUES (
                   'run:other', 'research', 'knowledge.search', 'completed', ?, 'digest',
                   'workspace:other'
               )""",
            (now,),
        )
        with pytest.raises(sqlite3.IntegrityError, match="cross-workspace relationship denied"):
            connection.execute(
                """INSERT INTO agent_events(
                       id, run_id, event_type, occurred_at, details, workspace_id
                   ) VALUES ('event:cross', 'run:other', 'started', ?, '{}', ?)""",
                (now, OWNER_WORKSPACE_ID),
            )

        with pytest.raises(sqlite3.IntegrityError, match="unknown workspace_id"):
            connection.execute(
                """INSERT INTO decisions(id, created_at, payload, workspace_id)
                   VALUES ('invalid-workspace-decision', ?, '{}', 'workspace:missing')""",
                (now,),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="explicit archival workflow"
        ):
            connection.execute(
                "DELETE FROM workspaces WHERE id = ?",
                (OWNER_WORKSPACE_ID,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="IDs are immutable"):
            connection.execute(
                "UPDATE workspaces SET id = 'workspace:renamed' WHERE id = ?",
                (OWNER_WORKSPACE_ID,),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="controlled migration"
        ):
            connection.execute(
                "UPDATE knowledge SET workspace_id = ? WHERE id = ?",
                (OWNER_WORKSPACE_ID, other_record.id),
            )



def test_legacy_export_refuses_to_mix_other_workspaces(tmp_path):
    database = tmp_path / "workspace-export-scope.sqlite3"
    app = create_app(str(database))
    record = KnowledgeRecord(
        kind="claim",
        title="Isolated workspace record",
        content="This record must not leak into the legacy owner export.",
        visibility="private",
    )
    now = record.created_at.isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:isolated', 'isolated', 'Isolated', 'shared',
                   'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, ?, ?, ?, 'workspace:isolated')""",
            (record.id, record.visibility, now, record.model_dump_json()),
        )

    with pytest.raises(ValueError, match="only the local owner workspace"):
        app.state.knowledge_store.export_workspace()



def test_domain_store_reads_default_to_owner_workspace(tmp_path):
    database = tmp_path / "default-workspace-scope.sqlite3"
    app = create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second', 'second', 'Second', 'personal',
                   'private', ?, '2026-12-07T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:second', 'workspace:second', ?,
                   'owner', 'active', '2026-12-07T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    knowledge = app.state.knowledge_store
    owner_record = KnowledgeRecord(
        kind="claim", title="Owner knowledge", content="Owner-only knowledge marker",
        visibility="private",
    )
    second_record = KnowledgeRecord(
        kind="claim", title="Second knowledge", content="Second-workspace knowledge marker",
        visibility="private",
    )
    knowledge.create(owner_record)
    knowledge.create(second_record, workspace_id="workspace:second")
    assert knowledge.get(second_record.id, workspace_id=None) is None
    assert knowledge.list(workspace_id=None) == []
    assert knowledge.list_revisions(second_record.id, workspace_id=None) == []
    assert knowledge.update(
        second_record.model_copy(update={"title": "Must not update"}),
        workspace_id=None,
    ) is None
    assert knowledge.delete(second_record.id, workspace_id=None) is False
    assert knowledge.export_all(workspace_id=None) == []
    # Explicitly missing identity must fail closed for personal-private records.
    assert knowledge.get(owner_record.id, workspace_id=None, principal_id=None) is None
    assert knowledge.list(workspace_id=None, principal_id=None) == []
    assert knowledge.list_revisions(
        owner_record.id, workspace_id=None, principal_id=None
    ) == []
    assert knowledge.update(
        owner_record.model_copy(update={"title": "Anonymous update"}),
        workspace_id=None, principal_id=None,
    ) is None
    assert knowledge.delete(
        owner_record.id, workspace_id=None, principal_id=None
    ) is False
    assert knowledge.export_all(workspace_id=None, principal_id=None) == []
    with pytest.raises(PermissionError):
        knowledge.export_workspace(workspace_id=None, principal_id=None)
    assert knowledge.get(second_record.id, workspace_id="workspace:second").id == second_record.id
    assert [item.id for item in knowledge.list(workspace_id="workspace:second")] == [second_record.id]
    assert [item.id for item in knowledge.export_all(workspace_id="workspace:second")] == [second_record.id]
    updated_second = knowledge.update(
        second_record.model_copy(update={"title": "Second knowledge updated"}),
        workspace_id="workspace:second",
    )
    assert updated_second is not None
    assert updated_second.title == "Second knowledge updated"
    assert knowledge.list_revisions(
        second_record.id, workspace_id="workspace:second"
    )
    assert knowledge.delete(second_record.id, workspace_id="workspace:second") is True
    assert knowledge.get(second_record.id, workspace_id="workspace:second") is None

    documents = DocumentStore(database)
    owner_document = documents.create("owner.txt", "owner-only scope marker")
    second_document = documents.create(
        "second.txt", "second-workspace scope marker",
        workspace_id="workspace:second",
    )

    assert [item["id"] for item in documents.list()] == [owner_document["id"]]
    assert documents.list(workspace_id=None) == []
    assert documents.get(second_document["id"]) is None
    assert documents.get(second_document["id"], workspace_id=None) is None
    assert documents.get_source_file(second_document["id"]) is None
    assert documents.get_source_file(second_document["id"], workspace_id=None) is None
    assert documents.get_source_chunk(
        second_document["id"], second_document["chunks"][0]["id"]
    ) is None
    second_chunk = documents.get_source_chunk(
        second_document["id"], second_document["chunks"][0]["id"],
        workspace_id="workspace:second",
    )
    assert second_chunk is not None
    assert second_chunk["document_id"] == second_document["id"]
    assert documents.verify_source(second_chunk, workspace_id="workspace:second")
    assert not documents.verify_source(second_chunk, workspace_id=OWNER_WORKSPACE_ID)
    assert [item["document_id"] for item in documents.search(
        "second-workspace", workspace_id="workspace:second"
    )] == [second_document["id"]]
    assert "second-workspace" in documents.prepare_context(
        "second-workspace", workspace_id="workspace:second"
    )["context"]
    assert all(
        item["document_id"] != second_document["id"]
        for item in documents.search("second-workspace")
    )
    assert "second-workspace" not in documents.prepare_context("second-workspace")["context"]

    memories = MemoryStore(database)
    owner_proposal = memories.create_proposal(
        title="Owner note", content="Owner-only memory content.",
        rationale="Owner scope regression.",
    )
    second_proposal = memories.create_proposal(
        title="Second note", content="Second-workspace memory content.",
        rationale="Cross-workspace regression.",
        workspace_id="workspace:second",
    )
    second_memory = memories.approve(
        second_proposal["id"], workspace_id="workspace:second"
    )
    second_proposal_extra = memories.create_proposal(
        title="Second note page two", content="Second-workspace second page.",
        rationale="Pagination isolation regression.",
        workspace_id="workspace:second",
    )
    second_memory_extra = memories.approve(
        second_proposal_extra["id"], workspace_id="workspace:second"
    )

    assert memories.get_proposal(second_proposal["id"]) is None
    assert memories.get_proposal(second_proposal["id"], workspace_id=None) is None
    assert [item["id"] for item in memories.list_proposals()] == [owner_proposal["id"]]
    assert memories.list_proposals(workspace_id=None) == []
    assert memories.get_memory(second_memory["id"]) is None
    assert memories.get_memory(second_memory["id"], workspace_id=None) is None
    assert memories.list_memories() == []
    assert memories.list_events(proposal_id=second_proposal["id"]) == []
    assert memories.list_events(proposal_id=second_proposal["id"], workspace_id=None) == []
    assert memories.list_events(
        proposal_id=second_proposal["id"], workspace_id="workspace:second"
    )
    assert memories.get_memory(
        second_memory["id"], workspace_id="workspace:second"
    )["id"] == second_memory["id"]
    second_page_one = memories.list_proposals_page(
        limit=1, workspace_id="workspace:second"
    )
    assert len(second_page_one["items"]) == 1
    assert second_page_one["items"][0]["workspace_id"] == "workspace:second"
    assert second_page_one["next_cursor"]
    second_page_two = memories.list_proposals_page(
        limit=1, cursor=second_page_one["next_cursor"],
        workspace_id="workspace:second",
    )
    assert len(second_page_two["items"]) == 1
    assert second_page_two["items"][0]["workspace_id"] == "workspace:second"
    assert second_page_two["items"][0]["id"] != second_page_one["items"][0]["id"]
    owner_page = memories.list_proposals_page(limit=10, workspace_id=None)
    assert owner_page["items"] == []
    assert memories.get_memory(
        second_memory_extra["id"], workspace_id="workspace:second"
    )["id"] == second_memory_extra["id"]
    memory_page_one = memories.list_memories_page(
        limit=1, workspace_id="workspace:second"
    )
    assert len(memory_page_one["items"]) == 1
    assert memory_page_one["items"][0]["workspace_id"] == "workspace:second"
    assert memory_page_one["next_cursor"]
    memory_page_two = memories.list_memories_page(
        limit=1, cursor=memory_page_one["next_cursor"],
        workspace_id="workspace:second",
    )
    assert len(memory_page_two["items"]) == 1
    assert memory_page_two["items"][0]["workspace_id"] == "workspace:second"
    assert memory_page_two["items"][0]["id"] != memory_page_one["items"][0]["id"]
    owner_memory_page = memories.list_memories_page(limit=10, workspace_id=None)
    assert owner_memory_page["items"] == []

    runtime = AgentRuntimeStore(database)
    owner_run = runtime.start_run("research", "knowledge.search", "owner-digest")
    second_run = runtime.start_run(
        "research", "knowledge.search", "second-digest",
        workspace_id="workspace:second",
    )
    assert [item["id"] for item in runtime.list_runs()] == [owner_run]
    assert runtime.list_runs(workspace_id=None) == []
    assert runtime.list_events(run_id=second_run) == []
    assert runtime.list_events(run_id=second_run, workspace_id=None) == []
    assert runtime.list_events(
        run_id=second_run, workspace_id="workspace:second"
    )



def test_remaining_domain_stores_fail_closed_on_explicit_null_workspace(tmp_path):
    database = tmp_path / "remaining-domain-store-scope.sqlite3"
    app = create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second-domain', 'second-domain', 'Second domain',
                   'shared', 'workspace', ?, '2026-12-07T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:second-domain', 'workspace:second-domain', ?,
                   'owner', 'active', '2026-12-07T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    knowledge = app.state.knowledge_store
    owner_a = KnowledgeRecord(kind="claim", title="Owner A", content="Owner A")
    owner_b = KnowledgeRecord(kind="claim", title="Owner B", content="Owner B")
    second_a = KnowledgeRecord(kind="claim", title="Second A", content="Second A")
    second_b = KnowledgeRecord(kind="claim", title="Second B", content="Second B")
    knowledge.create(owner_a)
    knowledge.create(owner_b)
    knowledge.create(second_a, workspace_id="workspace:second-domain")
    knowledge.create(second_b, workspace_id="workspace:second-domain")

    graph = ClaimGraphStore(database)
    owner_claim_a = graph.create_claim(
        ClaimNode(knowledge_id=owner_a.id, statement="Owner claim A", actor="owner")
    )
    owner_claim_b = graph.create_claim(
        ClaimNode(knowledge_id=owner_b.id, statement="Owner claim B", actor="owner")
    )
    second_claim_a = graph.create_claim(
        ClaimNode(knowledge_id=second_a.id, statement="Second claim A", actor="owner"),
        workspace_id="workspace:second-domain",
    )
    second_claim_b = graph.create_claim(
        ClaimNode(knowledge_id=second_b.id, statement="Second claim B", actor="owner"),
        workspace_id="workspace:second-domain",
    )
    owner_relation = graph.create_relation(
        ClaimRelation(
            source_claim_id=owner_claim_a.id,
            target_claim_id=owner_claim_b.id,
            relation="supports",
            rationale="Owner relation",
            actor="owner",
        )
    )
    second_relation = graph.create_relation(
        ClaimRelation(
            source_claim_id=second_claim_a.id,
            target_claim_id=second_claim_b.id,
            relation="supports",
            rationale="Second workspace relation",
            actor="owner",
        ),
        workspace_id="workspace:second-domain",
    )

    assert graph.get_claim(second_claim_a.id) is None
    assert graph.get_claim(second_claim_a.id, workspace_id=None) is None
    assert {item.id for item in graph.list_claims()} == {
        owner_claim_a.id, owner_claim_b.id
    }
    assert graph.list_claims(workspace_id=None) == []
    assert [item.id for item in graph.list_relations()] == [owner_relation.id]
    assert graph.list_relations(workspace_id=None) == []
    assert second_relation.id not in {
        item.id for item in graph.list_relations(workspace_id=OWNER_WORKSPACE_ID)
    }

    claim_assessments = ClaimAssessmentStore(database)
    owner_assessment = claim_assessments.create(
        ClaimAssessment(
            claim_id=owner_claim_a.id, classification="fact",
            rationale="Owner assessment", actor="owner",
        )
    )
    second_assessment = claim_assessments.create(
        ClaimAssessment(
            claim_id=second_claim_a.id, classification="hypothesis",
            rationale="Second workspace assessment", actor="owner",
        ),
        workspace_id="workspace:second-domain",
    )
    assert claim_assessments.list_for_claim(second_claim_a.id) == []
    assert [
        item.id for item in claim_assessments.list_for_claim(
            second_claim_a.id, workspace_id=None
        )
    ] == []
    assert [
        item.id for item in claim_assessments.latest_for_claims(
            [owner_claim_a.id, second_claim_a.id]
        )
    ] == [owner_assessment.id]
    assert [
        item.id for item in claim_assessments.latest_for_claims(
            [owner_claim_a.id, second_claim_a.id], workspace_id=None
        )
    ] == []
    assert second_assessment.id not in {
        item.id for item in claim_assessments.list_for_claim(
            second_claim_a.id, workspace_id=OWNER_WORKSPACE_ID
        )
    }

    evidence = EvidenceAssessmentStore(database)
    owner_evidence = evidence.create(
        EvidenceAssessment(
            knowledge_id=owner_a.id, source_id="source:owner",
            stance="supports", status="assessed", method="manual",
            notes="Owner evidence assessment", actor="owner",
        )
    )
    second_evidence = evidence.create(
        EvidenceAssessment(
            knowledge_id=second_a.id, source_id="source:second",
            stance="refutes", status="review_required", method="manual",
            notes="Second workspace evidence assessment", actor="owner",
        ),
        workspace_id="workspace:second-domain",
    )
    assert evidence.list_for_knowledge(second_a.id) == []
    assert evidence.list_for_knowledge(second_a.id, workspace_id=None) == []
    assert [
        item.id for item in evidence.latest_for_knowledge(owner_a.id)
    ] == [owner_evidence.id]
    assert [
        item.id for item in evidence.latest_for_knowledge(
            owner_a.id, workspace_id=None
        )
    ] == []
    assert second_evidence.id not in {
        item.id for item in evidence.list_for_knowledge(
            second_a.id, workspace_id=OWNER_WORKSPACE_ID
        )
    }

    owner_decision = DecisionRecord(
        title="Owner decision", question="Owner question", context="Owner context",
        alternatives=["A", "B"], selected_option="A", rationale="Owner rationale",
        actor="owner",
    )
    second_decision = DecisionRecord(
        title="Second decision", question="Second question", context="Second context",
        alternatives=["A", "B"], selected_option="B", rationale="Second rationale",
        actor="owner",
    )
    knowledge.create_decision(owner_decision)
    knowledge.create_decision(second_decision, workspace_id="workspace:second-domain")
    assert knowledge.get_decision(second_decision.id) is None
    assert knowledge.get_decision(second_decision.id, workspace_id=None) is None
    assert [item.id for item in knowledge.list_decisions(
        workspace_id=OWNER_WORKSPACE_ID
    )] == [owner_decision.id]
    assert knowledge.list_decisions(workspace_id=None) == []

    owner_conflict = KnowledgeConflict(
        record_a_id=min(owner_a.id, owner_b.id),
        record_b_id=max(owner_a.id, owner_b.id),
        reason="Owner conflict",
    )
    second_conflict = KnowledgeConflict(
        record_a_id=min(second_a.id, second_b.id),
        record_b_id=max(second_a.id, second_b.id),
        reason="Second workspace conflict",
    )
    knowledge.create_conflict(owner_conflict)
    knowledge.create_conflict(
        second_conflict, workspace_id="workspace:second-domain"
    )
    assert knowledge.get_conflict(second_conflict.id) is None
    assert knowledge.get_conflict(second_conflict.id, workspace_id=None) is None
    assert [item.id for item in knowledge.list_conflicts(
        workspace_id=OWNER_WORKSPACE_ID
    )] == [owner_conflict.id]
    assert knowledge.list_conflicts(workspace_id=None) == []



def test_claim_graph_hides_private_knowledge_from_non_author_within_workspace(tmp_path):
    database = tmp_path / "private-claim-graph.sqlite3"
    app = create_app(str(database))
    knowledge = app.state.knowledge_store
    graph = app.state.claim_graph_store

    first = KnowledgeRecord(
        kind="claim", title="Private source one", content="Owner-authored private source one",
        visibility="private",
    )
    second = KnowledgeRecord(
        kind="claim", title="Private source two", content="Owner-authored private source two",
        visibility="private",
    )
    knowledge.create(first, actor_id=OWNER_PRINCIPAL_ID)
    knowledge.create(second, actor_id=OWNER_PRINCIPAL_ID)

    first_claim = graph.create_claim(
        ClaimNode(knowledge_id=first.id, statement="Private claim one", actor="owner"),
        actor_id=OWNER_PRINCIPAL_ID,
    )
    second_claim = graph.create_claim(
        ClaimNode(knowledge_id=second.id, statement="Private claim two", actor="owner"),
        actor_id=OWNER_PRINCIPAL_ID,
    )
    relation = graph.create_relation(
        ClaimRelation(
            source_claim_id=first_claim.id,
            target_claim_id=second_claim.id,
            relation="supports",
            rationale="Private relation between owner-authored sources",
            actor="owner",
        ),
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert graph.get_claim(
        first_claim.id, principal_id=OWNER_PRINCIPAL_ID
    ) == first_claim
    assert {
        item.id for item in graph.list_claims(principal_id=OWNER_PRINCIPAL_ID)
    } == {first_claim.id, second_claim.id}
    assert graph.get_claim(
        first_claim.id, principal_id="principal:other-human"
    ) is None
    assert graph.list_claims(
        principal_id="principal:other-human"
    ) == []
    assert graph.list_relations(
        principal_id=OWNER_PRINCIPAL_ID
    ) == [relation]
    assert graph.list_relations(
        principal_id="principal:other-human"
    ) == []



def test_nested_relationship_updates_cannot_retarget_foreign_workspace_objects(tmp_path):
    database = tmp_path / "workspace-nested-update-guards.sqlite3"
    app = create_app(str(database))
    now = "2026-12-15T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:nested-other', 'nested-other', 'Nested other',
                   'shared', 'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )

    knowledge = app.state.knowledge_store
    owner_source = KnowledgeRecord(
        kind="claim", title="Owner source", content="Owner source for nested update test"
    )
    owner_target = KnowledgeRecord(
        kind="claim", title="Owner target", content="Owner target for nested update test"
    )
    foreign_source = KnowledgeRecord(
        kind="claim", title="Foreign source", content="Foreign source for nested update test"
    )
    foreign_target = KnowledgeRecord(
        kind="claim", title="Foreign target", content="Foreign target for nested update test"
    )
    knowledge.create(owner_source)
    knowledge.create(owner_target)
    knowledge.create(foreign_source, workspace_id="workspace:nested-other")
    knowledge.create(foreign_target, workspace_id="workspace:nested-other")

    updated_owner_source = knowledge.update(
        owner_source.model_copy(update={"title": "Owner source revised"})
    )
    assert updated_owner_source is not None
    with sqlite3.connect(database) as connection:
        revision_id = connection.execute(
            "SELECT revision FROM knowledge_revisions WHERE record_id = ? ORDER BY created_at DESC, revision DESC LIMIT 1",
            (owner_source.id,),
        ).fetchone()[0]

    owner_conflict = KnowledgeConflict(
        record_a_id=min(owner_source.id, owner_target.id),
        record_b_id=max(owner_source.id, owner_target.id),
        reason="Owner conflict before attempted retarget",
    )
    knowledge.create_conflict(owner_conflict)

    graph = app.state.claim_graph_store
    owner_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=owner_source.id,
            statement="Owner claim",
            actor="owner",
        )
    )
    owner_target_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=owner_target.id,
            statement="Owner target claim",
            actor="owner",
        )
    )
    foreign_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=foreign_source.id,
            statement="Foreign claim",
            actor="owner",
        ),
        workspace_id="workspace:nested-other",
    )
    foreign_target_claim = graph.create_claim(
        ClaimNode(
            knowledge_id=foreign_target.id,
            statement="Foreign target claim",
            actor="owner",
        ),
        workspace_id="workspace:nested-other",
    )
    relation = graph.create_relation(
        ClaimRelation(
            source_claim_id=owner_claim.id,
            target_claim_id=owner_target_claim.id,
            relation="supports",
            rationale="Same-workspace relation before attempted retarget",
            actor="owner",
        )
    )

    documents = app.state.document_store
    owner_document = documents.create("owner-nested.txt", "owner document")
    foreign_document = documents.create(
        "foreign-nested.txt",
        "foreign document",
        workspace_id="workspace:nested-other",
    )
    owner_chunk_id = owner_document["chunks"][0]["id"]

    claim_assessment = ClaimAssessmentStore(database).create(
        ClaimAssessment(
            claim_id=owner_claim.id,
            classification="fact",
            rationale="Owner claim assessment before attempted retarget",
            actor="owner",
        )
    )
    evidence_assessment = EvidenceAssessmentStore(database).create(
        EvidenceAssessment(
            knowledge_id=owner_source.id,
            source_id="source:owner-nested",
            stance="supports",
            status="assessed",
            method="manual",
            notes="Owner evidence assessment before attempted retarget",
            actor="owner",
        )
    )

    with sqlite3.connect(database) as connection:
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE claim_relations SET target_claim_id = ? WHERE id = ?",
                (foreign_claim.id, relation.id),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE claim_relations SET source_claim_id = ? WHERE id = ?",
                (foreign_claim.id, relation.id),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE document_chunks SET document_id = ? WHERE id = ?",
                (foreign_document["id"], owner_chunk_id),
            )

        persisted_relation = connection.execute(
            "SELECT target_claim_id FROM claim_relations WHERE id = ?",
            (relation.id,),
        ).fetchone()[0]
        persisted_document_id = connection.execute(
            "SELECT document_id FROM document_chunks WHERE id = ?",
            (owner_chunk_id,),
        ).fetchone()[0]
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE claim_assessments SET claim_id = ? WHERE id = ?",
                (foreign_claim.id, claim_assessment.id),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE evidence_assessments SET knowledge_id = ? WHERE id = ?",
                (foreign_source.id, evidence_assessment.id),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE knowledge_revisions SET record_id = ? WHERE record_id = ? AND revision = ?",
                (foreign_source.id, owner_source.id, revision_id),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE knowledge_conflicts SET record_a_id = ? WHERE id = ?",
                (foreign_source.id, owner_conflict.id),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                "UPDATE knowledge_conflicts SET record_b_id = ? WHERE id = ?",
                (foreign_source.id, owner_conflict.id),
            )

        persisted_claim_assessment_id = connection.execute(
            "SELECT claim_id FROM claim_assessments WHERE id = ?",
            (claim_assessment.id,),
        ).fetchone()[0]
        persisted_evidence_knowledge_id = connection.execute(
            "SELECT knowledge_id FROM evidence_assessments WHERE id = ?",
            (evidence_assessment.id,),
        ).fetchone()[0]
        persisted_revision_record_id = connection.execute(
            "SELECT record_id FROM knowledge_revisions WHERE record_id = ? AND revision = ?",
            (owner_source.id, revision_id),
        ).fetchone()[0]
        persisted_conflict_record_a_id = connection.execute(
            "SELECT record_a_id FROM knowledge_conflicts WHERE id = ?",
            (owner_conflict.id,),
        ).fetchone()[0]

    assert persisted_relation == owner_target_claim.id
    assert persisted_document_id == owner_document["id"]
    assert persisted_claim_assessment_id == owner_claim.id
    assert persisted_evidence_knowledge_id == owner_source.id
    assert persisted_revision_record_id == owner_source.id
    assert persisted_conflict_record_a_id == min(owner_source.id, owner_target.id)
    assert foreign_target_claim.id != owner_target_claim.id

def test_memory_and_agent_event_updates_cannot_retarget_foreign_workspace_parents(tmp_path):
    database = tmp_path / "workspace-memory-agent-update-guards.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:nested-memory-agent-other"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'nested-memory-agent-other', 'Nested memory agent other',
                         'shared', 'workspace', ?, '2026-12-15T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:nested-memory-agent-other', ?, ?, 'owner',
                         'active', '2026-12-15T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    documents = app.state.document_store
    owner_document = documents.create(
        "owner-memory-source.txt", "Owner memory source document."
    )
    foreign_document = documents.create(
        "foreign-memory-source.txt",
        "Foreign memory source document.",
        workspace_id=foreign_workspace,
    )
    memory = app.state.memory_store
    owner_proposal = memory.create_proposal(
        title="Owner proposal",
        content="Owner memory content",
        rationale="Exercise owner memory relationship guards.",
        source_document_id=owner_document["id"],
        source_chunk_id=owner_document["chunks"][0]["id"],
    )
    foreign_proposal = memory.create_proposal(
        title="Foreign proposal",
        content="Foreign memory content",
        rationale="Exercise foreign memory relationship guards.",
        source_document_id=foreign_document["id"],
        source_chunk_id=foreign_document["chunks"][0]["id"],
        workspace_id=foreign_workspace,
    )
    owner_memory = memory.approve(owner_proposal["id"])
    foreign_memory = memory.approve(
        foreign_proposal["id"], workspace_id=foreign_workspace
    )
    with sqlite3.connect(database) as connection:
        owner_event_id = connection.execute(
            "SELECT id FROM memory_events WHERE proposal_id = ? ORDER BY occurred_at, id LIMIT 1",
            (owner_proposal["id"],),
        ).fetchone()[0]
        owner_item_proposal_id = connection.execute(
            "SELECT proposal_id FROM memory_items WHERE id = ?",
            (owner_memory["id"],),
        ).fetchone()[0]
        owner_event_memory_id = connection.execute(
            "SELECT memory_id FROM memory_events WHERE id = ?",
            (owner_event_id,),
        ).fetchone()[0]

    agent_store = app.state.agent_runtime.store
    owner_run_id = agent_store.start_run(
        "researcher", "documents.search", "a" * 64
    )
    foreign_run_id = agent_store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id=foreign_workspace,
    )
    with sqlite3.connect(database) as connection:
        owner_agent_event_id = connection.execute(
            "SELECT id FROM agent_events WHERE run_id = ? ORDER BY occurred_at, id LIMIT 1",
            (owner_run_id,),
        ).fetchone()[0]

        for sql, parameters in (
            (
                "UPDATE memory_proposals SET source_document_id = ? WHERE id = ?",
                (foreign_document["id"], owner_proposal["id"]),
            ),
            (
                "UPDATE memory_proposals SET source_chunk_id = ? WHERE id = ?",
                (foreign_document["chunks"][0]["id"], owner_proposal["id"]),
            ),
            (
                "UPDATE memory_items SET proposal_id = ? WHERE id = ?",
                (foreign_proposal["id"], owner_memory["id"]),
            ),
            (
                "UPDATE memory_items SET source_document_id = ? WHERE id = ?",
                (foreign_document["id"], owner_memory["id"]),
            ),
            (
                "UPDATE memory_items SET source_chunk_id = ? WHERE id = ?",
                (foreign_document["chunks"][0]["id"], owner_memory["id"]),
            ),
            (
                "UPDATE memory_events SET proposal_id = ? WHERE id = ?",
                (foreign_proposal["id"], owner_event_id),
            ),
            (
                "UPDATE memory_events SET memory_id = ? WHERE id = ?",
                (foreign_memory["id"], owner_event_id),
            ),
            (
                "UPDATE agent_events SET run_id = ? WHERE id = ?",
                (foreign_run_id, owner_agent_event_id),
            ),
        ):
            with pytest.raises(
                sqlite3.IntegrityError, match="cross-workspace relationship denied"
            ):
                connection.execute(sql, parameters)

        assert connection.execute(
            "SELECT source_document_id FROM memory_proposals WHERE id = ?",
            (owner_proposal["id"],),
        ).fetchone()[0] == owner_document["id"]
        assert connection.execute(
            "SELECT source_chunk_id FROM memory_proposals WHERE id = ?",
            (owner_proposal["id"],),
        ).fetchone()[0] == owner_document["chunks"][0]["id"]
        assert connection.execute(
            "SELECT proposal_id FROM memory_items WHERE id = ?",
            (owner_memory["id"],),
        ).fetchone()[0] == owner_item_proposal_id
        assert connection.execute(
            "SELECT source_document_id FROM memory_items WHERE id = ?",
            (owner_memory["id"],),
        ).fetchone()[0] == owner_document["id"]
        assert connection.execute(
            "SELECT source_chunk_id FROM memory_items WHERE id = ?",
            (owner_memory["id"],),
        ).fetchone()[0] == owner_document["chunks"][0]["id"]
        assert connection.execute(
            "SELECT proposal_id, memory_id FROM memory_events WHERE id = ?",
            (owner_event_id,),
        ).fetchone() == (owner_proposal["id"], owner_event_memory_id)
        assert connection.execute(
            "SELECT run_id FROM agent_events WHERE id = ?",
            (owner_agent_event_id,),
        ).fetchone()[0] == owner_run_id

