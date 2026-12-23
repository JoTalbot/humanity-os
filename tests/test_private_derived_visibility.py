import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.models import ClaimAssessment, ClaimNode, ClaimRelation, EvidenceAssessment
from humanity_os.reasoning import ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_private_assessments_and_reasoning_are_visible_only_to_source_author(tmp_path):
    database = tmp_path / "private-derived-visibility.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50600))

    def create_record(title, visibility):
        response = client.post("/v1/knowledge", json={
            "kind": "claim",
            "title": title,
            "content": "A proposition with a source and declared evidence.",
            "visibility": visibility,
            "sources": [{"id": "source", "uri": f"https://example.org/{title.lower().replace(' ', '-')}"}],
            "evidence": [{
                "id": "evidence", "source_id": "source",
                "relation": "supports", "excerpt": "A bounded source excerpt.",
            }],
        })
        assert response.status_code == 201
        claim = client.post("/v1/claims", json={
            "knowledge_id": response.json()["id"],
            "statement": title,
            "evidence_ids": ["evidence"],
        })
        assert claim.status_code == 201
        return response.json(), claim.json()

    private_record, private_claim = create_record("Private proposition", "private")
    shared_record, shared_claim = create_record("Shared proposition", "shared")

    for record, claim in ((private_record, private_claim), (shared_record, shared_claim)):
        claim_assessment = client.post(
            f"/v1/claims/{claim['id']}/assessments",
            json={"classification": "hypothesis", "rationale": "Assessment for visibility testing."},
        )
        assert claim_assessment.status_code == 201
        evidence_assessment = client.post("/v1/evidence-assessments", json={
            "knowledge_id": record["id"],
            "source_id": "source",
            "evidence_id": "evidence",
            "stance": "supports",
            "status": "assessed",
            "method": "manual",
            "notes": "Assessment for visibility testing.",
        })
        assert evidence_assessment.status_code == 201

    other_principal = "principal:derived-visibility-reader"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second Reader', 'active', '2026-12-08T00:00:00+00:00')""",
            (other_principal,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:derived-visibility-reader', ?, ?, 'viewer', 'active',
                         '2026-12-08T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID, other_principal),
        )
        admin_principal = "principal:derived-visibility-admin"
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Workspace Admin', 'active', '2026-12-08T00:00:00+00:00')""",
            (admin_principal,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:derived-visibility-admin', ?, ?, 'admin', 'active',
                         '2026-12-08T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID, admin_principal),
        )

    graph_store = ClaimGraphStore(database)
    assert graph_store.get_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert graph_store.get_claim(
        shared_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ).id == shared_claim["id"]
    # Admin's workspace-wide role does not override personal-private authorship.
    assert graph_store.get_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=admin_principal,
    ) is None
    assert graph_store.get_claim(
        shared_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=admin_principal,
    ).id == shared_claim["id"]
    assert {
        item.id for item in graph_store.list_claims(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal,
        )
    } == {shared_claim["id"]}

    private_derived_relation = ClaimRelation(
        source_claim_id=private_claim["id"],
        target_claim_id=shared_claim["id"],
        relation="supports",
        rationale="Visibility must require access to both endpoint claims.",
        actor="owner",
    )
    graph_store.create_relation(
        private_derived_relation, workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert graph_store.list_relations(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal,
    ) == []

    claim_store = ClaimAssessmentStore(database)
    evidence_store = EvidenceAssessmentStore(database)
    assert len(claim_store.list_for_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 1
    assert claim_store.list_for_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert claim_store.list_for_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=admin_principal,
    ) == []
    assert claim_store.latest_for_claims(
        [private_claim["id"]], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert len(claim_store.latest_for_claims(
        [shared_claim["id"]], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    )) == 1

    # Missing principal context is anonymous, not an authorization bypass.
    assert claim_store.list_for_claim(
        private_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) == []
    assert claim_store.latest_for_claims(
        [private_claim["id"]], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) == []
    assert len(claim_store.list_for_claim(
        shared_claim["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    )) == 1
    assert len(claim_store.latest_for_claims(
        [shared_claim["id"]], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    )) == 1

    assert len(evidence_store.list_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 1
    assert evidence_store.list_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert evidence_store.list_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=admin_principal,
    ) == []
    assert evidence_store.latest_for_knowledge(
        private_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert len(evidence_store.latest_for_knowledge(
        shared_record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    )) == 1

    engine = app.state.reasoning_engine
    private_run = engine.run(
        ReasoningQuery(query="Private source", root_claim_id=private_claim["id"]),
        actor="owner", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    shared_run = engine.run(
        ReasoningQuery(query="Shared source", root_claim_id=shared_claim["id"]),
        actor="owner", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert engine.get(
        private_run.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert engine.get(
        private_run.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert engine.get(
        shared_run.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is not None
    # An explicit missing principal must not bypass private-authorship checks.
    assert engine.get(
        private_run.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) is None
    assert engine.get(
        shared_run.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) is not None



def test_private_derived_assessment_creation_requires_source_author_and_scope_is_explicit(tmp_path):
    database = tmp_path / "private-derived-write-scope.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50601))

    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Author-only source",
        "content": "Private source content.",
        "visibility": "private",
        "sources": [{"id": "source", "uri": "https://example.org/private"}],
        "evidence": [{
            "id": "evidence", "source_id": "source",
            "relation": "supports", "excerpt": "Private excerpt.",
        }],
    })
    assert knowledge.status_code == 201
    claim = client.post("/v1/claims", json={
        "knowledge_id": knowledge.json()["id"],
        "statement": "Private proposition",
        "evidence_ids": ["evidence"],
    })
    assert claim.status_code == 201

    other_principal = "principal:not-the-source-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Not Author', 'active', '2026-12-08T00:00:00+00:00')""",
            (other_principal,),
        )

    claims = ClaimAssessmentStore(database)
    evidence = EvidenceAssessmentStore(database)
    with pytest.raises(PermissionError):
        claims.create(
            ClaimAssessment(
                claim_id=claim.json()["id"],
                classification="hypothesis",
                rationale="Attempt by a non-author.",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_principal,
        )
    with pytest.raises(PermissionError):
        evidence.create(
            EvidenceAssessment(
                knowledge_id=knowledge.json()["id"],
                source_id="source",
                evidence_id="evidence",
                stance="supports",
                status="assessed",
                method="manual",
                notes="Attempt by a non-author.",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_principal,
        )

    # Permission failures must roll back the attempted rows and authorship metadata.
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM claim_assessments").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM evidence_assessments").fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type IN ('claim_assessments', 'evidence_assessments')"""
        ).fetchone()[0] == 0

    # Evidence assessments must never be created against a missing or foreign-workspace parent.
    for invalid_workspace, invalid_knowledge_id in (
        (OWNER_WORKSPACE_ID, "knowledge:missing-parent"),
        ("workspace:foreign-assessment-parent", knowledge.json()["id"]),
    ):
        with pytest.raises(ValueError):
            evidence.create(
                EvidenceAssessment(
                    knowledge_id=invalid_knowledge_id,
                    source_id="source",
                    evidence_id="evidence",
                    stance="supports",
                    status="assessed",
                    method="manual",
                    notes="Must not create an orphan or cross-workspace assessment.",
                    actor="owner",
                ),
                workspace_id=invalid_workspace,
                actor_id=OWNER_PRINCIPAL_ID,
            )

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM evidence_assessments").fetchone()[0] == 0

    # Neither an unknown workspace nor explicit None can broaden the read scope.
    assert claims.list_for_claim(
        claim.json()["id"], workspace_id="workspace:unknown",
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert claims.list_for_claim(
        claim.json()["id"], workspace_id=None,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert claims.latest_for_claims(
        [claim.json()["id"]], workspace_id="workspace:unknown",
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert evidence.list_for_knowledge(
        knowledge.json()["id"], workspace_id="workspace:unknown",
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert evidence.list_for_knowledge(
        knowledge.json()["id"], workspace_id=None,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []


def test_memory_reads_hide_personal_private_proposals_items_and_events(tmp_path):
    from humanity_os.memory import MemoryStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "private-memory-visibility.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = MemoryStore(database)
    private = store.create_proposal(
        title="Private memory proposal",
        content="Only the author should read this memory.",
        rationale="Private source-derived note.",
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    shared = store.create_proposal(
        title="Shared memory proposal",
        content="Workspace members can read this memory.",
        rationale="Shared source-derived note.",
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    with store._connect() as connection:
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'memory_proposals' AND resource_id = ?""",
            (shared["id"],),
        )
    private_item = store.approve(private["id"], actor_id=OWNER_PRINCIPAL_ID)
    shared_item = store.approve(shared["id"], actor_id=OWNER_PRINCIPAL_ID)
    private_pending = store.create_proposal(
        title="Private pending proposal",
        content="A pending private proposal.",
        rationale="Mutation authorization regression.",
        actor_id=OWNER_PRINCIPAL_ID, actor_kind="human",
    )
    other = "principal:memory-visibility-reader"
    with store._connect() as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Memory Reader', 'active', '2026-12-09T00:00:00+00:00')""",
            (other,),
        )
        assert connection.execute(
            """SELECT visibility FROM resource_authorship
               WHERE resource_type = 'memory_items' AND resource_id = ?""",
            (shared_item["id"],),
        ).fetchone()[0] == "workspace"
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'memory_events' AND visibility = 'workspace'
                 AND resource_id IN (SELECT id FROM memory_events WHERE proposal_id = ?)""",
            (shared["id"],),
        ).fetchone()[0] == 1

    with pytest.raises(LookupError):
        store.approve(
            private_pending["id"], workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other, principal_id=other,
        )
    with pytest.raises(LookupError):
        store.reject(
            private_pending["id"], workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other, principal_id=other,
        )
    assert store.get_proposal(
        private_pending["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["status"] == "pending_review"
    assert store.set_archived(
        private_item["id"], True, workspace_id=OWNER_WORKSPACE_ID,
        actor_id=other, principal_id=other,
    ) is None
    assert store.get_memory(
        private_item["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["status"] == "active"
    assert store.get_proposal(
        private["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=other
    ) is None
    assert store.get_proposal(
        shared["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=other
    ) is not None
    assert {item["id"] for item in store.list_proposals(
        status="approved", workspace_id=OWNER_WORKSPACE_ID, principal_id=other
    )} == {shared["id"]}
    assert store.get_memory(
        private_item["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=other
    ) is None
    assert store.get_memory(
        shared_item["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=other
    ) is not None
    archived_shared = store.set_archived(
        shared_item["id"], True, workspace_id=OWNER_WORKSPACE_ID,
        actor_id=other, principal_id=other,
    )
    assert archived_shared is not None and archived_shared["status"] == "archived"
    assert store.list_events(
        memory_id=shared_item["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other,
    )[-1]["event_type"] == "memory_archived"
    assert {item["id"] for item in store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other
    )} == {shared_item["id"]}
    assert store.list_events(
        proposal_id=private["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=other
    ) == []
    assert store.list_events(
        proposal_id=private["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )


def test_non_author_cannot_create_relation_from_private_derived_claims(tmp_path):
    database = tmp_path / "private-derived-relation-write.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50603))

    def create_claim(title, visibility):
        knowledge = client.post("/v1/knowledge", json={
            "kind": "claim",
            "title": title,
            "content": f"Source content for {title}.",
            "visibility": visibility,
        })
        assert knowledge.status_code == 201
        claim = client.post("/v1/claims", json={
            "knowledge_id": knowledge.json()["id"],
            "statement": title,
            "evidence_ids": [],
        })
        assert claim.status_code == 201
        return claim.json()["id"]

    private_claim_id = create_claim("Private endpoint", "private")
    shared_claim_id = create_claim("Shared endpoint", "shared")
    other_principal = "principal:relation-non-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Non Author', 'active', '2026-12-09T00:00:00+00:00')""",
            (other_principal,),
        )

    relation = ClaimRelation(
        source_claim_id=private_claim_id,
        target_claim_id=shared_claim_id,
        relation="supports",
        rationale="A non-author must not derive a relation from private material.",
        actor="owner",
    )
    graph = ClaimGraphStore(database)
    with pytest.raises(PermissionError):
        graph.create_relation(
            relation, workspace_id=OWNER_WORKSPACE_ID, actor_id=other_principal,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?", (relation.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (relation.id,),
        ).fetchone()[0] == 0


def test_decisions_and_conflicts_hide_private_source_identifiers_from_non_authors(tmp_path):
    from humanity_os.models import DecisionRecord, KnowledgeConflict
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "private-decision-conflict-visibility.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50604))

    def create_record(title, visibility):
        response = client.post("/v1/knowledge", json={
            "kind": "claim", "title": title, "content": f"Content for {title}.",
            "visibility": visibility,
        })
        assert response.status_code == 201, response.text
        return response.json()["id"]

    private_id = create_record("Private derived source", "private")
    shared_id = create_record("Shared derived source", "shared")
    other_principal = "principal:derived-record-outsider"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Derived Outsider', 'active', '2026-12-09T00:00:00+00:00')""",
            (other_principal,),
        )

    store = KnowledgeStore(database)
    decision = DecisionRecord(
        title="Private-linked decision",
        question="Which source should guide the choice?",
        context="The context references a private source.",
        alternatives=["A", "B"], selected_option="A",
        rationale="The private source supports A.",
        related_knowledge_ids=[private_id], actor="owner",
    )
    store.create_decision(
        decision, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
    )
    conflict = KnowledgeConflict(
        record_a_id=min(private_id, shared_id),
        record_b_id=max(private_id, shared_id),
        reason="A private source is one endpoint.",
    )
    store.create_conflict(
        conflict, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
    )

    assert store.get_decision(
        decision.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == decision
    assert store.get_conflict(
        conflict.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == conflict
    assert store.get_decision(
        decision.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert store.list_decisions(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal,
    ) == []
    assert store.get_conflict(
        conflict.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert store.list_conflicts(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal,
    ) == []
    assert store.decide_conflict(
        conflict.id, "resolved", "Must not mutate an invisible conflict.",
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal,
    ) is None

    foreign_decision = decision.model_copy(update={"id": "decision:foreign-write"})
    with pytest.raises(PermissionError):
        store.create_decision(
            foreign_decision, workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_principal,
        )
    foreign_conflict = conflict.model_copy(update={"id": "conflict:foreign-write"})
    with pytest.raises(PermissionError):
        store.create_conflict(
            foreign_conflict, workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_principal,
        )



def test_memory_reads_fail_closed_without_authorship_registry(tmp_path):
    from humanity_os.memory import MemoryStore

    database = tmp_path / "missing-memory-authorship.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Private proposal",
        content="Must not be visible without authorship metadata.",
        rationale="Fail-closed regression.",
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    item = store.approve(proposal["id"], actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.get_memory(
        item["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []


def test_derived_reads_fail_closed_without_authorship_registry(tmp_path):
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "missing-authorship-derived.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50609))

    def create_record(title, visibility):
        response = client.post("/v1/knowledge", json={
            "kind": "claim",
            "title": title,
            "content": "Source content for missing-registry visibility.",
            "visibility": visibility,
            "sources": [{"id": "source", "uri": f"https://example.org/{title.lower()}"}],
            "evidence": [{
                "id": "evidence", "source_id": "source",
                "relation": "supports", "excerpt": "Source excerpt.",
            }],
        })
        assert response.status_code == 201
        claim = client.post("/v1/claims", json={
            "knowledge_id": response.json()["id"],
            "statement": title,
            "evidence_ids": ["evidence"],
        })
        assert claim.status_code == 201
        assessment = client.post("/v1/evidence-assessments", json={
            "knowledge_id": response.json()["id"], "source_id": "source",
            "evidence_id": "evidence", "stance": "supports",
            "status": "assessed", "method": "manual", "notes": "Test assessment.",
        })
        assert assessment.status_code == 201
        return response.json(), claim.json()

    private_record, private_claim = create_record("Private missing registry", "private")
    shared_record, shared_claim = create_record("Shared missing registry", "shared")
    engine = app.state.reasoning_engine
    run = engine.run(
        ReasoningQuery(query="Registry removal", root_claim_id=shared_claim["id"]),
        actor="owner", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    knowledge = KnowledgeStore(database)
    graph = ClaimGraphStore(database)
    evidence = EvidenceAssessmentStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")
    assert knowledge.get(private_record["id"]) is None
    assert knowledge.get(shared_record["id"]) is not None
    assert knowledge.list(principal_id=OWNER_PRINCIPAL_ID)
    assert graph.get_claim(private_claim["id"]) is None
    assert graph.list_claims() == []
    assert graph.list_relations() == []
    with pytest.raises(PermissionError):
        graph.create_claim(
            ClaimNode(
                knowledge_id=shared_record["id"],
                statement="Cannot create a claim without authorship metadata.",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(PermissionError):
        evidence.create(
            EvidenceAssessment(
                knowledge_id=shared_record["id"], source_id="source",
                evidence_id="evidence", stance="supports", status="assessed",
                method="manual", notes="Cannot create without authorship metadata.",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(PermissionError):
        graph.create_relation(
            ClaimRelation(
                source_claim_id=private_claim["id"],
                target_claim_id=shared_claim["id"],
                relation="supports",
                rationale="Missing authorship metadata must not authorize private links.",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    assert evidence.list_for_knowledge(
        private_record["id"], principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert evidence.latest_for_knowledge(
        shared_record["id"], principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert engine.get(
        run.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None



def test_evidence_assessments_fail_closed_when_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "missing-evidence-authorship.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50610))
    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Private evidence source",
        "content": "Evidence assessment rows must not survive missing authorship proof.",
        "visibility": "private",
        "sources": [{"id": "source", "uri": "https://example.org/private-evidence"}],
        "evidence": [{
            "id": "evidence", "source_id": "source",
            "relation": "supports", "excerpt": "Private evidence excerpt.",
        }],
    })
    assert knowledge.status_code == 201, knowledge.text
    assessment_response = client.post("/v1/evidence-assessments", json={
        "knowledge_id": knowledge.json()["id"],
        "source_id": "source",
        "evidence_id": "evidence",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Existing private assessment.",
    })
    assert assessment_response.status_code == 201, assessment_response.text

    store = EvidenceAssessmentStore(database)
    assessment = EvidenceAssessment(
        knowledge_id=knowledge.json()["id"],
        source_id="source",
        evidence_id="evidence",
        stance="supports",
        status="assessed",
        method="manual",
        notes="Must not persist without authorship metadata.",
        actor="owner",
    )
    unknown_principal = "principal:unknown-evidence-reader"
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0]
        connection.execute("DROP TABLE resource_authorship")

    for principal_id in (OWNER_PRINCIPAL_ID, unknown_principal, None):
        assert store.list_for_knowledge(
            knowledge.json()["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) == []
        assert store.latest_for_knowledge(
            knowledge.json()["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) == []
        with pytest.raises(PermissionError, match="resource authorship metadata"):
            store.create(
                assessment.model_copy(update={"id": f"assessment:{principal_id}"}),
                workspace_id=OWNER_WORKSPACE_ID,
                actor_id=principal_id,
            )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0] == before
