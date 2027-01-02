import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_claim_and_evidence_assessment_stores_respect_explicit_workspace_scope(tmp_path):
    database = tmp_path / "assessment-workspace-matrix.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50800))
    workspace_id = "workspace:assessment-matrix"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'assessment-matrix', 'Assessment Matrix', 'shared', 'workspace', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, "2026-12-09T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:assessment-matrix-owner', ?, ?, 'owner', 'active', ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, "2026-12-09T00:00:00+00:00"),
        )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    client.headers.update({
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
    })
    source = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Second-workspace assessment source",
        "content": "A source that belongs only to the selected workspace.",
        "sources": [{"id": "source", "uri": "https://example.org/assessment-matrix"}],
        "evidence": [{
            "id": "evidence",
            "source_id": "source",
            "relation": "supports",
            "excerpt": "A bounded assessment excerpt.",
        }],
    })
    assert source.status_code == 201, source.text
    claim = client.post("/v1/claims", json={
        "knowledge_id": source.json()["id"],
        "statement": "A second-workspace proposition",
        "evidence_ids": ["evidence"],
    })
    assert claim.status_code == 201, claim.text

    claim_assessment = client.post(
        f"/v1/claims/{claim.json()['id']}/assessments",
        json={"classification": "hypothesis", "rationale": "Second-workspace review."},
    )
    assert claim_assessment.status_code == 201, claim_assessment.text
    evidence_assessment = client.post("/v1/evidence-assessments", json={
        "knowledge_id": source.json()["id"],
        "source_id": "source",
        "evidence_id": "evidence",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Second-workspace evidence review.",
    })
    assert evidence_assessment.status_code == 201, evidence_assessment.text

    claims = ClaimAssessmentStore(database)
    evidence = EvidenceAssessmentStore(database)
    claim_id = claim.json()["id"]
    knowledge_id = source.json()["id"]
    second_claim = client.post("/v1/claims", json={
        "knowledge_id": knowledge_id,
        "statement": "A second proposition in the same workspace.",
        "evidence_ids": ["evidence"],
    })
    assert second_claim.status_code == 201, second_claim.text
    foreign_relation = client.post("/v1/claim-relations", json={
        "source_claim_id": claim_id,
        "target_claim_id": second_claim.json()["id"],
        "relation": "supports",
        "rationale": "Both endpoints belong to the second workspace.",
    })
    assert foreign_relation.status_code == 201, foreign_relation.text

    # The selected second workspace can read its assessment history and latest views.
    assert [row.id for row in claims.list_for_claim(
        claim_id, workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID
    )] == [claim_assessment.json()["id"]]
    assert [row.id for row in claims.latest_for_claims(
        [claim_id], workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID
    )] == [claim_assessment.json()["id"]]
    assert [row.id for row in evidence.list_for_knowledge(
        knowledge_id, workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID
    )] == [evidence_assessment.json()["id"]]
    assert [row.id for row in evidence.latest_for_knowledge(
        knowledge_id, workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID
    )] == [evidence_assessment.json()["id"]]

    # Owner-default, explicit None, and unknown workspaces must not reveal those rows.
    assert claims.list_for_claim(
        claim_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert claims.latest_for_claims(
        [claim_id], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert claims.list_for_claim(
        claim_id, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert claims.latest_for_claims(
        [claim_id], workspace_id="workspace:unknown", principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert claims.latest_for_claims(
        [claim_id], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert evidence.list_for_knowledge(
        knowledge_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert evidence.latest_for_knowledge(
        knowledge_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert evidence.latest_for_knowledge(
        knowledge_id, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert evidence.latest_for_knowledge(
        knowledge_id, workspace_id="workspace:unknown", principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert evidence.list_for_knowledge(
        knowledge_id, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert evidence.latest_for_knowledge(
        knowledge_id, workspace_id="workspace:unknown", principal_id=OWNER_PRINCIPAL_ID
    ) == []

    # A known foreign parent ID must not expose its known assessment child
    # through the owner workspace's nested HTTP route or permit a new child.
    client.headers["X-Humanity-Workspace"] = OWNER_WORKSPACE_ID

    # Direct claim retrieval must also resolve the known ID only inside
    # the selected workspace, not merely hide its assessment children.
    foreign_claim_read = client.get(f"/v1/claims/{claim_id}")
    assert foreign_claim_read.status_code == 404

    # Claim-relation routes must not disclose a known foreign endpoint or
    # accept a relation whose endpoints are outside the selected workspace.
    # First retain a positive control in the workspace that owns the relation.
    client.headers["X-Humanity-Workspace"] = workspace_id
    own_relation_history = client.get(
        "/v1/claim-relations", params={"claim_id": claim_id}
    )
    assert own_relation_history.status_code == 200
    assert [item["id"] for item in own_relation_history.json()] == [
        foreign_relation.json()["id"]
    ]

    client.headers["X-Humanity-Workspace"] = OWNER_WORKSPACE_ID
    foreign_relation_history = client.get(
        "/v1/claim-relations", params={"claim_id": claim_id}
    )
    missing_relation_history = client.get(
        "/v1/claim-relations",
        params={"claim_id": "claim:assessment-matrix-missing"},
    )
    assert foreign_relation_history.status_code == 404
    assert foreign_relation_history.content == missing_relation_history.content
    assert foreign_relation.json()["id"] not in foreign_relation_history.text
    assert "Both endpoints belong to the second workspace." not in foreign_relation_history.text

    rejected_foreign_relation = client.post("/v1/claim-relations", json={
        "source_claim_id": claim_id,
        "target_claim_id": second_claim.json()["id"],
        "relation": "supports",
        "rationale": "Foreign claim endpoints must reject relation creation.",
    })
    assert rejected_foreign_relation.status_code == 404

    # Evidence-assessment routes must resolve the parent knowledge record in
    # the selected workspace before exposing history or accepting a child row.
    foreign_evidence_history = client.get(
        "/v1/evidence-assessments", params={"knowledge_id": knowledge_id}
    )
    assert foreign_evidence_history.status_code == 404
    rejected_evidence_create = client.post("/v1/evidence-assessments", json={
        "knowledge_id": knowledge_id,
        "source_id": "source",
        "evidence_id": "evidence",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "A foreign knowledge parent must reject this child.",
    })
    assert rejected_evidence_create.status_code == 404
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE knowledge_id = ?",
            (knowledge_id,),
        ).fetchone()[0] == 1

    # A known foreign claim ID must be indistinguishable from a missing
    # claim at the nested assessment-history HTTP boundary. Neither the
    # assessment ID nor its private rationale may appear in the response.
    nested_history = client.get(f"/v1/claims/{claim_id}/assessments")
    missing_nested_history = client.get(
        "/v1/claims/assessment-matrix-missing/assessments"
    )
    assert nested_history.status_code == 404
    assert nested_history.content == missing_nested_history.content
    assert claim_assessment.json()["id"] not in nested_history.text
    assert "Second-workspace review." not in nested_history.text

    # Positive control: the owning workspace can still retrieve its history.
    client.headers["X-Humanity-Workspace"] = workspace_id
    own_nested_history = client.get(f"/v1/claims/{claim_id}/assessments")
    assert own_nested_history.status_code == 200
    assert [item["id"] for item in own_nested_history.json()] == [
        claim_assessment.json()["id"]
    ]
    client.headers["X-Humanity-Workspace"] = OWNER_WORKSPACE_ID

    rejected_create = client.post(
        f"/v1/claims/{claim_id}/assessments",
        json={"classification": "fact", "rationale": "Foreign parent must reject writes."},
    )
    assert rejected_create.status_code == 404
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?",
            (claim_assessment.json()["id"],),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE claim_id = ?",
            (claim_id,),
        ).fetchone()[0] == 1


def test_decisions_and_conflicts_respect_explicit_workspace_scope(tmp_path):
    from humanity_os.models import DecisionRecord, KnowledgeConflict, KnowledgeRecord
    from humanity_os.schema import OWNER_WORKSPACE_ID
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "decision-conflict-workspace-matrix.sqlite3"
    create_app(str(database))
    store = KnowledgeStore(database)
    second_workspace = "workspace:decision-conflict-matrix"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'decision-conflict-matrix', 'Decision Conflict Matrix',
                         'shared', 'workspace', ?, '2026-12-09T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:decision-conflict-matrix', ?, ?, 'owner',
                         'active', '2026-12-09T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )

    decision = DecisionRecord(
        title="Second-workspace decision",
        question="Which scoped option should be selected?",
        context="This decision belongs only to the selected workspace.",
        alternatives=["Option A", "Option B"],
        selected_option="Option B",
        rationale="The second workspace selected option B.",
        actor="owner",
    )
    store.create_decision(
        decision, workspace_id=second_workspace, actor_id=OWNER_PRINCIPAL_ID
    )

    first = KnowledgeRecord(
        kind="claim", title="Conflict source A", content="Second-workspace source A."
    )
    second = KnowledgeRecord(
        kind="claim", title="Conflict source B", content="Second-workspace source B."
    )
    store.create(first, workspace_id=second_workspace, actor_id=OWNER_PRINCIPAL_ID)
    store.create(second, workspace_id=second_workspace, actor_id=OWNER_PRINCIPAL_ID)
    record_a_id, record_b_id = sorted((first.id, second.id))
    conflict = KnowledgeConflict(
        record_a_id=record_a_id,
        record_b_id=record_b_id,
        reason="These records require a workspace-local review.",
    )
    store.create_conflict(
        conflict, workspace_id=second_workspace, actor_id=OWNER_PRINCIPAL_ID
    )

    # The selected workspace can retrieve its decision and conflict history.
    assert store.get_decision(
        decision.id, workspace_id=second_workspace
    ) == decision
    assert [item.id for item in store.list_decisions(
        workspace_id=second_workspace
    )] == [decision.id]
    assert store.get_conflict(
        conflict.id, workspace_id=second_workspace
    ) == conflict
    assert [item.id for item in store.list_conflicts(
        workspace_id=second_workspace
    )] == [conflict.id]

    # Omitted, explicit None, owner, and unknown scopes must not disclose or
    # mutate records that belong to the second workspace.
    assert store.get_decision(decision.id) is None
    assert store.get_decision(decision.id, workspace_id=None) is None
    assert store.get_decision(
        decision.id, workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert store.get_decision(
        decision.id, workspace_id="workspace:unknown"
    ) is None
    assert store.list_decisions() == []
    assert store.list_decisions(workspace_id=None) == []
    assert store.list_decisions(workspace_id="workspace:unknown") == []

    assert store.get_conflict(conflict.id) is None
    assert store.get_conflict(conflict.id, workspace_id=None) is None
    assert store.get_conflict(
        conflict.id, workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert store.get_conflict(
        conflict.id, workspace_id="workspace:unknown"
    ) is None
    assert store.list_conflicts() == []
    assert store.list_conflicts(workspace_id=None) == []
    assert store.list_conflicts(workspace_id="workspace:unknown") == []
    assert store.decide_conflict(
        conflict.id, "resolved", "Must not resolve outside its workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
    ) is None
    assert store.decide_conflict(
        conflict.id, "resolved", "Unknown workspace cannot resolve it.",
        workspace_id="workspace:unknown",
    ) is None
    assert store.get_conflict(
        conflict.id, workspace_id=second_workspace
    ).status == "pending_review"

    resolved = store.decide_conflict(
        conflict.id, "resolved", "Reviewed in the owning workspace.",
        workspace_id=second_workspace,
    )
    assert resolved is not None and resolved.status == "resolved"
    assert store.get_conflict(
        conflict.id, workspace_id=second_workspace
    ).resolution_note == "Reviewed in the owning workspace."



def test_private_parent_authorship_must_be_human_not_service_id_collision(tmp_path):
    import pytest

    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import (
        ClaimAssessment,
        ClaimNode,
        EvidenceAssessment,
        KnowledgeRecord,
    )
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "private-parent-actor-kind.sqlite3"
    create_app(str(database))
    colliding_id = "principal:actor-kind-collision"

    # Actor IDs are namespaced by actor_kind in the registry. A service ID
    # must never be mistaken for a human author merely because its text
    # happens to equal an active principal ID.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Non-author admin', 'active', ?)""",
            (colliding_id, "2026-12-23T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO service_identities(id, name, status, created_at)
               VALUES (?, 'Background service', 'active', ?)""",
            (colliding_id, "2026-12-23T00:00:00+00:00"),
        )

    private_record = KnowledgeRecord(
        kind="claim",
        title="Service-authored private source",
        content=(
            "This private source belongs to a service identity, "
            "not the colliding human."
        ),
        visibility="private",
    )
    KnowledgeStore(database).create(
        private_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=colliding_id,
        actor_kind="service",
    )

    claim = ClaimNode(
        knowledge_id=private_record.id,
        statement="A claim derived from a service-authored private source",
        actor="system",
    )
    # Seed the child row directly so each adapter's parent-author check is
    # exercised independently of the claim-creation check below.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id)
               VALUES (?, ?, ?, ?, ?)""",
            (
                claim.id,
                claim.knowledge_id,
                claim.created_at.isoformat(),
                claim.model_dump_json(),
                OWNER_WORKSPACE_ID,
            ),
        )

    with pytest.raises(PermissionError, match="author"):
        ClaimGraphStore(database).create_claim(
            ClaimNode(
                knowledge_id=private_record.id,
                statement="Non-author must not create another claim",
                actor="system",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=colliding_id,
        )

    with pytest.raises(PermissionError, match="author"):
        ClaimAssessmentStore(database).create(
            ClaimAssessment(
                claim_id=claim.id,
                classification="fact",
                rationale="Non-author assessment must be denied.",
                actor="system",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=colliding_id,
        )

    with pytest.raises(PermissionError, match="author"):
        EvidenceAssessmentStore(database).create(
            EvidenceAssessment(
                knowledge_id=private_record.id,
                source_id="service-source",
                stance="supports",
                status="assessed",
                method="manual",
                notes="Non-author evidence assessment must be denied.",
                actor="system",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=colliding_id,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claims"
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0] == 0
