import pytest

from humanity_os.app import create_app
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
from humanity_os.reasoning import ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_private_source_assessments_are_visible_only_to_the_source_author(tmp_path):
    app = create_app(str(tmp_path / "private-derived-assessments.sqlite3"))
    author_id = OWNER_PRINCIPAL_ID
    other_id = "principal:other-reader"
    knowledge = KnowledgeRecord(
        kind="observation",
        title="Private source",
        content="Personal source material",
        visibility="private",
        sources=[{"id": "source:private", "uri": "https://example.org/private"}],
    )
    app.state.knowledge_store.create(
        knowledge, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )
    claim = ClaimNode(
        knowledge_id=knowledge.id,
        statement="A private derived claim",
        actor="owner",
    )
    ClaimGraphStore(app.state.knowledge_store.database_path).create_claim(
        claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )
    claim_assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="fact",
        rationale="Private assessment",
        actor="owner",
    )
    evidence_assessment = EvidenceAssessment(
        knowledge_id=knowledge.id,
        source_id="source:private",
        stance="supports",
        status="assessed",
        method="manual",
        notes="Private evidence assessment",
        actor="owner",
    )
    claim_store = ClaimAssessmentStore(app.state.knowledge_store.database_path)
    evidence_store = EvidenceAssessmentStore(app.state.knowledge_store.database_path)
    claim_store.create(
        claim_assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )
    evidence_store.create(
        evidence_assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )

    with pytest.raises(ValueError, match="parent is unavailable"):
        claim_store.create(
            ClaimAssessment(
                claim_id=claim.id,
                classification="hypothesis",
                rationale="Attempt by another principal",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_id,
        )
    with pytest.raises(ValueError, match="parent is unavailable"):
        evidence_store.create(
            EvidenceAssessment(
                knowledge_id=knowledge.id,
                source_id="source:private",
                stance="supports",
                status="assessed",
                method="manual",
                notes="Attempt by another principal",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_id,
        )

    shared_knowledge = KnowledgeRecord(
        kind="observation",
        title="Shared source",
        content="Workspace-visible source material",
        visibility="shared",
    )
    app.state.knowledge_store.create(
        shared_knowledge, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )
    shared_claim = ClaimNode(
        knowledge_id=shared_knowledge.id,
        statement="A workspace-visible derived claim",
        actor="owner",
    )
    graph = ClaimGraphStore(app.state.knowledge_store.database_path)
    graph.create_claim(
        shared_claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )
    with pytest.raises(ValueError, match="visible to the principal"):
        graph.create_relation(
            ClaimRelation(
                source_claim_id=claim.id,
                target_claim_id=shared_claim.id,
                relation="supports",
                rationale="Attempt to link a private claim",
                actor="owner",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_id,
        )

    # The parent may later be shared, but the assessment's original private
    # authorship must remain personal-private.
    with app.state.knowledge_store._connect() as connection:
        connection.execute("UPDATE knowledge SET visibility = 'shared' WHERE id = ?", (knowledge.id,))

    assert claim_store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) == [claim_assessment]
    assert claim_store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) == [claim_assessment]
    assert claim_store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_id
    ) == []
    assert claim_store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID, principal_id=other_id
    ) == []

    assert evidence_store.list_for_knowledge(
        knowledge.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) == [evidence_assessment]
    assert evidence_store.latest_for_knowledge(
        knowledge.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) == [evidence_assessment]
    assert evidence_store.list_for_knowledge(
        knowledge.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_id
    ) == []
    assert evidence_store.latest_for_knowledge(
        knowledge.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_id
    ) == []
    assert evidence_store.list_for_knowledge(
        knowledge.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) == []
    assert claim_store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) == []
    run = app.state.reasoning_engine.run(
        ReasoningQuery(query="private derived assessment", root_claim_id=claim.id, max_depth=0),
        actor="owner", workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id,
    )
    assert app.state.reasoning_engine.get(
        run.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) == run
    assert app.state.reasoning_engine.get(
        run.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_id
    ) is None
    assert app.state.reasoning_engine.get(
        run.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) is None

    with app.state.knowledge_store._connect() as connection:
        run_authorship = connection.execute(
            "SELECT visibility, actor_id FROM resource_authorship "
            "WHERE resource_type = 'reasoning_runs' AND resource_id = ?", (run.id,)
        ).fetchone()
        assert run_authorship["visibility"] == "personal_private"
        assert run_authorship["actor_id"] == author_id
        for resource_type, resource_id in (
            ("claim_assessments", claim_assessment.id),
            ("evidence_assessments", evidence_assessment.id),
        ):
            row = connection.execute(
                "SELECT visibility, actor_id FROM resource_authorship "
                "WHERE resource_type = ? AND resource_id = ?",
                (resource_type, resource_id),
            ).fetchone()
            assert row["visibility"] == "personal_private"
            assert row["actor_id"] == author_id

def test_reasoning_run_inherits_private_knowledge_authorship_after_visibility_change(tmp_path):
    app = create_app(str(tmp_path / "private-source-authorship-reasoning.sqlite3"))
    author_id = OWNER_PRINCIPAL_ID
    other_id = "principal:private-source-other-reader"
    knowledge = KnowledgeRecord(
        kind="observation",
        title="Authorship-private source",
        content="Source remains private by authorship",
        visibility="private",
    )
    app.state.knowledge_store.create(
        knowledge, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )
    claim = ClaimNode(
        knowledge_id=knowledge.id,
        statement="Claim derived from authorship-private source",
        actor="owner",
    )
    graph = ClaimGraphStore(app.state.knowledge_store.database_path)
    graph.create_claim(claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id)

    # A later visibility-field change must not override the immutable authorship registry.
    with app.state.knowledge_store._connect() as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'shared' WHERE id = ?", (knowledge.id,)
        )

    run = app.state.reasoning_engine.run(
        ReasoningQuery(
            query="authorship private source",
            root_claim_id=claim.id,
            max_depth=0,
        ),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    assert app.state.reasoning_engine.get(
        run.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    ) == run
    assert app.state.reasoning_engine.get(
        run.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_id
    ) is None
    with app.state.knowledge_store._connect() as connection:
        row = connection.execute(
            """SELECT visibility, actor_id FROM resource_authorship
               WHERE resource_type = 'reasoning_runs' AND resource_id = ?""",
            (run.id,),
        ).fetchone()
    assert row["visibility"] == "personal_private"
    assert row["actor_id"] == author_id
