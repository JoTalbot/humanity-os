from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    DecisionRecord,
    EvidenceAssessment,
    KnowledgeConflict,
    KnowledgeRecord,
)
from humanity_os.reasoning import ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_private_source_assessments_and_reasoning_remain_author_only(tmp_path):
    database = tmp_path / "private-derived-visibility.sqlite3"
    app = create_app(str(database))
    other_principal = "principal:another-member"

    record = KnowledgeRecord(
        kind="claim",
        title="Personal-private source",
        content="This source and derived review must remain author-only.",
        sources=[{"id": "private-source", "uri": "https://example.org/private"}],
    )
    app.state.knowledge_store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    claim = ClaimNode(
        knowledge_id=record.id,
        statement="A claim derived from personal-private material.",
        actor="owner",
    )
    app.state.claim_graph_store.create_claim(
        claim,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    claim_assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="hypothesis",
        rationale="The source is still under review.",
        actor="owner",
    )
    claim_store = ClaimAssessmentStore(database)
    claim_store.create(
        claim_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    evidence_assessment = EvidenceAssessment(
        knowledge_id=record.id,
        source_id="private-source",
        stance="supports",
        status="assessed",
        method="manual",
        notes="Reviewed by the source author.",
        actor="owner",
    )
    evidence_store = EvidenceAssessmentStore(database)
    evidence_store.create(
        evidence_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert claim_store.list_for_claim(
        claim.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [claim_assessment]
    assert claim_store.latest_for_claims(
        [claim.id],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [claim_assessment]
    assert claim_store.list_for_claim(
        claim.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert claim_store.latest_for_claims(
        [claim.id],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []

    assert evidence_store.list_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [evidence_assessment]
    assert evidence_store.latest_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [evidence_assessment]
    assert evidence_store.list_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []
    assert evidence_store.latest_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []

    run = app.state.reasoning_engine.run(
        ReasoningQuery(
            query="Explain the private claim without disclosing it to another member",
            root_claim_id=claim.id,
        ),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert run.claim_assessments == [claim_assessment]
    assert app.state.reasoning_engine.get(
        run.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None
    assert app.state.reasoning_engine.get(
        run.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == run


def test_conflicts_and_decisions_inherit_private_knowledge_visibility(tmp_path):
    import sqlite3

    import pytest

    database = tmp_path / "private-conflicts-decisions.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    source_author = "principal:private-source-author"
    admin_principal = "principal:workspace-admin"
    with sqlite3.connect(database) as connection:
        for principal_id, display_name in (
            (source_author, "Private source author"),
            (admin_principal, "Workspace admin"),
        ):
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', '2026-12-19T00:00:00+00:00')""",
                (principal_id, display_name),
            )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', '2026-12-19T00:00:00+00:00')""",
            ("membership:private-derived-admin", OWNER_WORKSPACE_ID, admin_principal),
        )

    private_a = KnowledgeRecord(
        kind="observation",
        title="Private source A",
        content="Only its author may see derived records.",
    )
    private_b = KnowledgeRecord(
        kind="observation",
        title="Private source B",
        content="A second private source.",
    )
    store.create(
        private_a,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=source_author,
    )
    store.create(
        private_b,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=source_author,
    )

    conflict = KnowledgeConflict(
        record_a_id=min(private_a.id, private_b.id),
        record_b_id=max(private_a.id, private_b.id),
        reason="These private records appear to conflict.",
    )
    store.create_conflict(
        conflict,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=source_author,
    )
    decision = DecisionRecord(
        title="Private-source decision",
        question="Which private interpretation should be retained?",
        context="This decision is derived from personal-private knowledge.",
        alternatives=["A", "B"],
        selected_option="A",
        rationale="The source author selected A.",
        related_knowledge_ids=[private_a.id],
        actor="owner",
    )
    store.create_decision(
        decision,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=source_author,
    )

    assert store.get_conflict(
        conflict.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) == conflict
    assert store.list_conflicts(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) == [conflict]
    assert store.get_decision(
        decision.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) == decision
    assert store.list_decisions(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ) == [decision]

    for non_author in (OWNER_PRINCIPAL_ID, admin_principal):
        assert store.get_conflict(
            conflict.id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=non_author,
        ) is None
        assert store.list_conflicts(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=non_author,
        ) == []
        assert store.get_decision(
            decision.id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=non_author,
        ) is None
        assert store.list_decisions(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=non_author,
        ) == []
        assert store.decide_conflict(
            conflict.id,
            "resolved",
            "A non-author must not decide this private conflict.",
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=non_author,
        ) is None

    with pytest.raises(ValueError, match="unavailable to the acting principal"):
        store.create_conflict(
            KnowledgeConflict(
                record_a_id=min(private_a.id, private_b.id),
                record_b_id=max(private_a.id, private_b.id),
                reason="A non-author cannot derive a conflict from private sources.",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(ValueError, match="unavailable to the acting principal"):
        store.create_decision(
            decision.model_copy(update={"id": "decision:foreign-author"}),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=admin_principal,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM knowledge_conflicts WHERE workspace_id = ?",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM decisions WHERE workspace_id = ?",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0] == 1
    assert store.get_conflict(
        conflict.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=source_author,
    ).status == "pending_review"


def test_conflict_and_decision_writes_roll_back_without_authorship_registry(
    tmp_path, monkeypatch
):
    import sqlite3

    import pytest

    app = create_app(str(tmp_path / "derived-authorship-required.sqlite3"))
    store = app.state.knowledge_store
    first = KnowledgeRecord(
        kind="observation", title="First", content="First source."
    )
    second = KnowledgeRecord(
        kind="observation", title="Second", content="Second source."
    )
    store.create(first, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    store.create(second, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    monkeypatch.setattr(
        "humanity_os.store.record_resource_authorship",
        lambda *args, **kwargs: False,
    )

    with pytest.raises(RuntimeError, match="Conflict authorship registry"):
        store.create_conflict(
            KnowledgeConflict(
                record_a_id=min(first.id, second.id),
                record_b_id=max(first.id, second.id),
                reason="This write must roll back without authorship.",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(RuntimeError, match="Decision authorship registry"):
        store.create_decision(
            DecisionRecord(
                title="No un-attributed decision",
                question="Should this be persisted?",
                context="The authorship registry is unavailable.",
                alternatives=["Persist", "Reject"],
                selected_option="Reject",
                rationale="Derived resources must have authorship.",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(store.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM knowledge_conflicts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 0
