from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    EvidenceAssessment,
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
