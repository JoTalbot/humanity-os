import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def _add_second_member(database):
    principal_id = "principal:workspace-export-private-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private Author', 'active', '2026-12-09T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:workspace-export-private-author', ?, ?, 'editor',
                   'active', '2026-12-09T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID, principal_id),
        )
    return principal_id


def _create_private_record(store, principal_id):
    record = KnowledgeRecord(
        kind="claim",
        title="Author-only export marker",
        content="PRIVATE-EXPORT-CONTENT-MUST-NOT-LEAK",
        visibility="private",
    )
    store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=principal_id,
    )
    return record


def test_workspace_export_fails_closed_when_current_schema_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "workspace-export-missing-authorship.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone()
        connection.execute("DROP TABLE resource_authorship")

    with pytest.raises(PermissionError, match="authorship registry"):
        store.export_workspace(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )


def test_workspace_export_fails_closed_when_a_resource_authorship_row_is_missing(tmp_path):
    database = tmp_path / "workspace-export-missing-authorship-row.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)
    record = _create_private_record(store, OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("knowledge", record.id),
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("knowledge", record.id),
        ).fetchone()[0] == 0

    with pytest.raises(PermissionError, match="complete resource authorship metadata"):
        store.export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)

    # The normal read path must hide rows whose authorship metadata is missing.
    # Inspect the persisted payload directly to prove the denied export did not
    # delete or mutate the source record.
    with sqlite3.connect(database) as connection:
        payload_row = connection.execute(
            "SELECT payload FROM knowledge WHERE id = ?", (record.id,)
        ).fetchone()
        assert payload_row is not None
        assert json.loads(payload_row[0])["content"] == "PRIVATE-EXPORT-CONTENT-MUST-NOT-LEAK"
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("knowledge", record.id),
        ).fetchone()[0] == 0

def test_workspace_export_denies_owner_when_another_member_has_private_records(tmp_path):
    database = tmp_path / "workspace-export-private-owner.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50700))
    second_author = _add_second_member(database)
    _create_private_record(app.state.knowledge_store, second_author)

    response = client.get("/v1/workspace/export")

    assert response.status_code == 403
    assert "PRIVATE-EXPORT-CONTENT-MUST-NOT-LEAK" not in response.text


def test_workspace_export_allows_private_records_to_their_author(tmp_path):
    database = tmp_path / "workspace-export-private-author.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    second_author = _add_second_member(database)
    record = _create_private_record(app.state.knowledge_store, second_author)

    exported = KnowledgeStore(database).export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=second_author,
    )

    exported_ids = {row["id"] for row in exported["tables"]["knowledge"]}
    assert record.id in exported_ids


def test_workspace_export_combines_workspace_and_private_author_filters(tmp_path):
    database = tmp_path / "workspace-export-combined-scope.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.knowledge_store
    other_workspace = "workspace:export-private-second"
    other_principal = "principal:export-private-second-author"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second Workspace Author', 'active',
                       '2026-12-14T00:00:00+00:00')""",
            (other_principal,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'export-private-second', 'Export Private Second',
                         'shared', 'workspace', ?, '2026-12-14T00:00:00+00:00')""",
            (other_workspace, other_principal),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:export-private-second-owner', ?, ?,
                         'owner', 'active', '2026-12-14T00:00:00+00:00')""",
            (other_workspace, other_principal),
        )

    owner_record = KnowledgeRecord(
        kind="observation", title="Owner export marker", content="OWNER-ONLY-EXPORT"
    )
    second_record = KnowledgeRecord(
        kind="observation",
        title="Second workspace private marker",
        content="SECOND-WORKSPACE-PRIVATE-EXPORT",
        visibility="private",
    )
    store.create(
        owner_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    store.create(
        second_record,
        workspace_id=other_workspace,
        actor_id=other_principal,
    )

    owner_export = store.export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert {row["id"] for row in owner_export["tables"]["knowledge"]} == {
        owner_record.id
    }

    with pytest.raises(PermissionError, match="personal-private"):
        store.export_workspace(
            workspace_id=other_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    author_export = store.export_workspace(
        workspace_id=other_workspace,
        principal_id=other_principal,
    )
    assert {row["id"] for row in author_export["tables"]["knowledge"]} == {
        second_record.id
    }
    assert "OWNER-ONLY-EXPORT" not in str(author_export)


def test_workspace_export_applies_private_author_filter_to_agent_runs_and_events(tmp_path):
    from humanity_os.agent_runtime import AgentRuntimeStore

    database = tmp_path / "workspace-export-private-agent.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    second_author = _add_second_member(database)
    run_id = AgentRuntimeStore(database).start_run(
        "researcher",
        "knowledge.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=second_author,
    )

    with pytest.raises(PermissionError, match="personal-private"):
        KnowledgeStore(database).export_workspace(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    author_export = KnowledgeStore(database).export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=second_author,
    )
    assert {row["id"] for row in author_export["tables"]["agent_runs"]} == {run_id}
    assert {
        row["run_id"] for row in author_export["tables"]["agent_events"]
    } == {run_id}


def test_private_author_export_import_transfers_authorship_to_new_local_owner(tmp_path):
    source_db = tmp_path / "private-author-source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_author = _add_second_member(source_db)
    record = _create_private_record(source_app.state.knowledge_store, source_author)
    export_path = tmp_path / "private-author-export.json"
    export_path.write_text(
        json.dumps(
            KnowledgeStore(source_db).export_workspace(
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=source_author,
            )
        ),
        encoding="utf-8",
    )

    target_db = tmp_path / "private-author-target.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "private-author-target-safety.sqlite3"
    )

    target_store = KnowledgeStore(target_db)
    assert target_store.get(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert target_store.get(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) is None
    with sqlite3.connect(target_db) as connection:
        authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record.id,),
        ).fetchone()
    assert authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")


def test_private_document_export_import_transfers_document_and_chunk_authorship(tmp_path):
    import base64
    import hashlib

    from humanity_os.documents import DocumentStore

    source_db = tmp_path / "private-document-source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_author = _add_second_member(source_db)
    document = source_app.state.document_store.create(
        "private-author-document.txt",
        "PRIVATE-DOCUMENT-CONTENT-MUST-REMAIN-AUTHOR-SCOPED",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=source_author,
    )
    original_bytes = b"PRIVATE-ORIGINAL-SOURCE-MUST-REMAIN-AUTHOR-SCOPED"
    with sqlite3.connect(source_db) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                document["id"],
                hashlib.sha256(original_bytes).hexdigest(),
                "application/octet-stream",
                "test-parser",
                "1",
                None,
                base64.b64encode(original_bytes).decode("ascii"),
                "[]",
                OWNER_WORKSPACE_ID,
            ),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES (
                   'document_sources', ?, ?, 'human', ?, 'personal_private',
                   '2026-12-15T00:00:00+00:00'
               )""",
            (document["id"], OWNER_WORKSPACE_ID, source_author),
        )
    with pytest.raises(PermissionError, match="personal-private"):
        KnowledgeStore(source_db).export_workspace(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    export_path = tmp_path / "private-document-export.json"
    export_path.write_text(
        json.dumps(
            KnowledgeStore(source_db).export_workspace(
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=source_author,
            )
        ),
        encoding="utf-8",
    )

    target_db = tmp_path / "private-document-target.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "private-document-target-safety.sqlite3"
    )

    target_store = DocumentStore(target_db)
    imported = target_store.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert imported is not None
    assert imported["chunks"][0]["content"] == "PRIVATE-DOCUMENT-CONTENT-MUST-REMAIN-AUTHOR-SCOPED"
    assert target_store.get(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) is None
    imported_source = target_store.get_source_file(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert imported_source is not None
    assert imported_source["content"] == original_bytes
    assert imported_source["sha256"] == hashlib.sha256(original_bytes).hexdigest()
    assert target_store.get_source_file(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) is None
    with sqlite3.connect(target_db) as connection:
        authorship = connection.execute(
            """SELECT resource_type, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type IN ('documents', 'document_chunks', 'document_sources')
                 AND (resource_id = ? OR resource_id IN (
                     SELECT id FROM document_chunks WHERE document_id = ?
                 ))
               ORDER BY resource_type, resource_id""",
            (document["id"], document["id"]),
        ).fetchall()
    assert authorship
    assert all(
        actor_kind == "human"
        and actor_id == OWNER_PRINCIPAL_ID
        and visibility == "personal_private"
        for _, actor_kind, actor_id, visibility in authorship
    )


def test_private_memory_proposal_export_import_transfers_authorship(tmp_path):
    from humanity_os.memory import MemoryStore

    source_db = tmp_path / "private-memory-source.sqlite3"
    create_app(str(source_db), allow_unauthenticated_local=True)
    source_author = _add_second_member(source_db)
    source_store = MemoryStore(source_db)
    proposal = source_store.create_proposal(
        title="Private memory proposal",
        content="PRIVATE-MEMORY-PROPOSAL-MUST-REMAIN-AUTHOR-SCOPED",
        rationale="A private proposal export/import regression.",
        actor="editor",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=source_author,
        actor_kind="human",
    )
    memory = source_store.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=source_author,
        principal_id=source_author,
    )
    with pytest.raises(PermissionError, match="personal-private"):
        KnowledgeStore(source_db).export_workspace(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    export_path = tmp_path / "private-memory-export.json"
    export_path.write_text(
        json.dumps(
            KnowledgeStore(source_db).export_workspace(
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=source_author,
            )
        ),
        encoding="utf-8",
    )
    target_db = tmp_path / "private-memory-target.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "private-memory-target-safety.sqlite3"
    )

    target_store = MemoryStore(target_db)
    assert target_store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert target_store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) is None
    assert target_store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert target_store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) is None
    owner_events = target_store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [event["event_type"] for event in owner_events] == [
        "proposal_created", "proposal_approved"
    ]
    assert target_store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) == []
    with sqlite3.connect(target_db) as connection:
        event_authorship = connection.execute(
            """SELECT resource_id, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'memory_events'
                 AND resource_id IN (
                     SELECT id FROM memory_events WHERE proposal_id = ?
                 )
               ORDER BY resource_id""",
            (proposal["id"],),
        ).fetchall()
        proposal_authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'memory_proposals' AND resource_id = ?""",
            (proposal["id"],),
        ).fetchone()
        memory_authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'memory_items' AND resource_id = ?""",
            (memory["id"],),
        ).fetchone()
    assert proposal_authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")
    assert memory_authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")
    assert len(event_authorship) == 2
    assert all(
        actor_kind == "human"
        and actor_id == OWNER_PRINCIPAL_ID
        and visibility == "personal_private"
        for _, actor_kind, actor_id, visibility in event_authorship
    )


def test_private_claim_evidence_and_relation_export_import_rebuilds_local_authorship(tmp_path):
    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.evidence import EvidenceAssessmentStore

    source_db = tmp_path / "private-derived-source.sqlite3"
    source_app = create_app(str(source_db), allow_unauthenticated_local=True)
    source_client = TestClient(source_app, client=("127.0.0.1", 50610))

    def create_claim(title, visibility):
        record_response = source_client.post("/v1/knowledge", json={
            "kind": "claim",
            "title": title,
            "content": f"{title} content for portable privacy verification.",
            "visibility": visibility,
            "sources": [{"id": "source", "uri": f"https://example.org/{title.lower().replace(' ', '-')}"}],
            "evidence": [{
                "id": "evidence", "source_id": "source",
                "relation": "supports", "excerpt": "A bounded source excerpt.",
            }],
        })
        assert record_response.status_code == 201, record_response.text
        claim_response = source_client.post("/v1/claims", json={
            "knowledge_id": record_response.json()["id"],
            "statement": title,
            "evidence_ids": ["evidence"],
        })
        assert claim_response.status_code == 201, claim_response.text
        return record_response.json(), claim_response.json()

    private_record, private_claim = create_claim("Portable private claim", "private")
    _shared_record, shared_claim = create_claim("Portable shared claim", "shared")

    claim_assessment = source_client.post(
        f"/v1/claims/{private_claim['id']}/assessments",
        json={"classification": "hypothesis", "rationale": "Private claim assessment."},
    )
    assert claim_assessment.status_code == 201, claim_assessment.text
    evidence_assessment = source_client.post("/v1/evidence-assessments", json={
        "knowledge_id": private_record["id"],
        "source_id": "source",
        "evidence_id": "evidence",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Private evidence assessment.",
    })
    assert evidence_assessment.status_code == 201, evidence_assessment.text
    relation = source_client.post("/v1/claim-relations", json={
        "source_claim_id": private_claim["id"],
        "target_claim_id": shared_claim["id"],
        "relation": "supports",
        "rationale": "Private endpoint must constrain the derived relation.",
    })
    assert relation.status_code == 201, relation.text

    export_path = tmp_path / "private-derived-export.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source_db).export_workspace(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )),
        encoding="utf-8",
    )
    target_db = tmp_path / "private-derived-target.sqlite3"
    create_app(str(target_db), allow_unauthenticated_local=True)
    KnowledgeStore(target_db).import_workspace(
        export_path, tmp_path / "private-derived-target-safety.sqlite3"
    )

    other_principal = "principal:portable-derived-reader"
    with sqlite3.connect(target_db) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Portable Derived Reader', 'active', '2026-12-15T00:00:00+00:00')""",
            (other_principal,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:portable-derived-reader', ?, ?, 'admin', 'active',
                         '2026-12-15T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID, other_principal),
        )

    graph = ClaimGraphStore(target_db)
    claim_assessments = ClaimAssessmentStore(target_db)
    evidence_assessments = EvidenceAssessmentStore(target_db)
    assert graph.get_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert graph.get_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert claim_assessments.list_for_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert claim_assessments.list_for_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    # Explicitly missing workspace scope must not fall back to the owner workspace.
    assert claim_assessments.list_for_claim(
        private_claim["id"], workspace_id=None,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert claim_assessments.latest_for_claims(
        [private_claim["id"]], workspace_id=None,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert evidence_assessments.list_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert evidence_assessments.list_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert evidence_assessments.latest_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert evidence_assessments.latest_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert evidence_assessments.latest_for_knowledge(
        private_record["id"], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert evidence_assessments.latest_for_knowledge(
        private_record["id"], workspace_id="workspace:unknown",
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert graph.list_relations(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert graph.list_relations(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal,
    ) == []

    with sqlite3.connect(target_db) as connection:
        authorship = connection.execute(
            """SELECT resource_type, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type IN (
                   'claims', 'claim_relations', 'claim_assessments', 'evidence_assessments'
               )
               AND workspace_id = ?
               ORDER BY resource_type, resource_id""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()
    expected_types = {
        "claims", "claim_relations", "claim_assessments", "evidence_assessments"
    }
    assert expected_types.issubset({row[0] for row in authorship})
    assert all(
        actor_kind == "human"
        and actor_id == OWNER_PRINCIPAL_ID
        and visibility == "personal_private"
        for _, actor_kind, actor_id, visibility in authorship
    )

def test_memory_and_document_stores_fail_closed_on_explicit_null_workspace(tmp_path):
    from humanity_os.documents import DocumentStore
    from humanity_os.memory import MemoryStore

    database = tmp_path / "null-workspace-store-reads.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)

    documents = DocumentStore(database)
    document = documents.create(
        "null-scope-private.txt",
        "Private document content must not be returned without an explicit workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert documents.get(document["id"], workspace_id=None) is None
    assert documents.get_source_file(document["id"], workspace_id=None) is None
    assert documents.get_source_chunk(
        document["id"], document["chunks"][0]["id"], workspace_id=None,
    ) is None
    assert documents.verify_source({
        "document_id": document["id"],
        "chunk_id": document["chunks"][0]["id"],
        "content_hash": document["chunks"][0]["content_hash"],
    }, workspace_id=None) is False
    assert documents.list(workspace_id=None) == []
    assert documents.search("private", workspace_id=None) == []
    assert documents.delete(document["id"], workspace_id=None) is False
    assert documents.get(document["id"], workspace_id=OWNER_WORKSPACE_ID) is not None

    memory = MemoryStore(database)
    proposal = memory.create_proposal(
        title="Null scope memory",
        content="This proposal must not be visible without workspace scope.",
        rationale="Regression coverage for explicit null scope.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert memory.get_proposal(proposal["id"], workspace_id=None) is None
    assert memory.list_proposals(workspace_id=None) == []
    assert memory.list_proposals_page(workspace_id=None) == {
        "items": [], "next_cursor": None, "pending_count": 0,
    }
    assert memory.list_events(
        proposal_id=proposal["id"], workspace_id=None,
    ) == []

    approved = memory.approve(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert memory.get_memory(approved["id"], workspace_id=None) is None
    assert memory.list_memories_page(workspace_id=None) == {
        "items": [], "next_cursor": None,
    }
    assert memory.get_memory(
        approved["id"], workspace_id=OWNER_WORKSPACE_ID,
    ) is not None

def test_knowledge_and_claim_graph_stores_fail_closed_on_explicit_null_workspace(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import ClaimNode

    database = tmp_path / "knowledge-graph-null-scope.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)
    record = KnowledgeRecord(
        kind="claim",
        title="Null scope graph marker",
        content="Knowledge and graph records require an explicit workspace scope.",
    )
    store.create(record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    assert store.get(record.id, workspace_id=None) is None
    assert store.list(workspace_id=None) == []
    assert store.list_revisions(record.id, workspace_id=None) == []
    assert store.get_conflict("missing-conflict", workspace_id=None) is None
    assert store.list_conflicts(workspace_id=None) == []
    assert store.get_decision("missing-decision", workspace_id=None) is None
    assert store.list_decisions(workspace_id=None) == []
    assert store.export_all(workspace_id=None) == []
    assert store.get(record.id, workspace_id=OWNER_WORKSPACE_ID) is not None
    assert [item.id for item in store.export_all(workspace_id=OWNER_WORKSPACE_ID)] == [record.id]

    graph = ClaimGraphStore(database)
    claim = ClaimNode(
        knowledge_id=record.id,
        statement="An explicit workspace is required.",
        actor="owner",
    )
    graph.create_claim(
        claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
    )
    assert graph.get_claim(claim.id, workspace_id=None) is None
    assert graph.list_claims(knowledge_id=record.id, workspace_id=None) == []
    assert graph.list_relations(claim_id=claim.id, workspace_id=None) == []
    assert graph.get_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
    ) is not None


def test_workspace_export_fails_closed_when_revision_authorship_row_is_missing(tmp_path):
    database = tmp_path / "workspace-export-missing-revision-authorship.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)
    record = _create_private_record(store, OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        revision = connection.execute(
            "SELECT revision FROM knowledge_revisions WHERE record_id = ?",
            (record.id,),
        ).fetchone()[0]
        resource_id = f"{record.id}:{revision}"
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("knowledge_revisions", resource_id),
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("knowledge_revisions", resource_id),
        ).fetchone()[0] == 0

    with pytest.raises(PermissionError, match="complete resource authorship metadata"):
        store.export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM knowledge_revisions WHERE record_id = ? AND revision = ?",
            (record.id, revision),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("knowledge_revisions", resource_id),
        ).fetchone()[0] == 0


def test_workspace_export_fails_closed_when_document_source_authorship_row_is_missing(tmp_path):
    import base64
    import hashlib

    from humanity_os.documents import DocumentStore

    database = tmp_path / "workspace-export-missing-document-source-authorship.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    document_store = DocumentStore(database)
    document = document_store.create(
        "export-source.txt",
        "Document source export attribution marker.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"PRIVATE-SOURCE-BYTES-MUST-REMAIN-PRESENT"
    source_id = document["id"]
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                source_id,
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
               ) VALUES (?, ?, ?, 'human', ?, 'workspace', '2026-12-24T00:00:00+00:00')""",
            ("document_sources", source_id, OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("document_sources", source_id),
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("document_sources", source_id),
        ).fetchone()[0] == 0

    store = KnowledgeStore(database)
    with pytest.raises(PermissionError, match="complete resource authorship metadata"):
        store.export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        retained = connection.execute(
            "SELECT source_bytes_base64 FROM document_sources WHERE document_id = ?",
            (source_id,),
        ).fetchone()
        assert retained is not None
        assert base64.b64decode(retained[0]) == source_bytes
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ? AND resource_id = ?",
            ("document_sources", source_id),
        ).fetchone()[0] == 0

