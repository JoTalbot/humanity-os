from __future__ import annotations

import pytest

from humanity_os.answer_context import AnswerContextRequest
from humanity_os.app import create_app
from humanity_os.citation_verification import CitationValidationRequest
from humanity_os.independence import IndependenceQuery
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    EvidenceAssessment,
    KnowledgeRecord,
)
from humanity_os.reasoning import ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_unknown_workspace_cannot_read_known_resources_across_store_families(tmp_path):
    app = create_app(str(tmp_path / "unknown-workspace-matrix.sqlite3"))
    knowledge = app.state.knowledge_store
    documents = app.state.document_store
    memory = app.state.memory_store
    claims = app.state.claim_graph_store
    claim_assessments = app.state.claim_assessment_store
    evidence_assessments = app.state.evidence_assessment_store
    reasoning = app.state.reasoning_engine
    agent_store = app.state.agent_runtime.store
    unknown_workspace = "workspace:unknown-scope-matrix"

    record = KnowledgeRecord(
        kind="claim",
        title="Known owner source",
        content="This content must not appear in an unknown workspace.",
        sources=[{"id": "source:unknown-scope", "uri": "https://example.org/unknown-scope"}],
    )
    knowledge.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    document = documents.create(
        "known-owner-document.md",
        "A source passage that belongs only to the owner workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk_id = document["chunks"][0]["id"]
    proposal = memory.create_proposal(
        title="Known owner memory",
        content="A private durable memory.",
        rationale="A source-backed memory fixture.",
        source_document_id=document["id"],
        source_chunk_id=chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        access_principal_id=OWNER_PRINCIPAL_ID,
    )
    approved = memory.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    claim = ClaimNode(
        knowledge_id=record.id,
        statement="A claim attached to the owner source.",
        actor="owner",
    )
    claims.create_claim(
        claim,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    claim_assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="hypothesis",
        rationale="A private assessment fixture.",
        actor="owner",
    )
    claim_assessments.create(
        claim_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    evidence_assessment = EvidenceAssessment(
        knowledge_id=record.id,
        source_id="source:unknown-scope",
        stance="supports",
        status="assessed",
        method="manual",
        notes="A private evidence assessment fixture.",
        actor="owner",
    )
    evidence_assessments.create(
        evidence_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    reasoning_run = reasoning.run(
        ReasoningQuery(
            query="Explain the owner-only claim.",
            root_claim_id=claim.id,
        ),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    agent_run_id = agent_store.start_run(
        "researcher",
        "knowledge.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert knowledge.get(
        record.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert knowledge.list(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert knowledge.list_revisions(
        record.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    assert documents.get(
        document["id"],
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert documents.get_source_chunk(
        document["id"],
        chunk_id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert documents.list(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert documents.search(
        "owner workspace source passage",
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    assert memory.get_proposal(
        proposal["id"],
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert memory.list_proposals(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert memory.get_memory(
        approved["id"],
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert memory.list_memories(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert memory.list_events(
        proposal_id=proposal["id"],
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    assert claims.get_claim(
        claim.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert claims.list_claims(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert claims.list_relations(
        claim_id=claim.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert claim_assessments.list_for_claim(
        claim.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert claim_assessments.latest_for_claims(
        [claim.id],
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert evidence_assessments.list_for_knowledge(
        record.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert evidence_assessments.latest_for_knowledge(
        record.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    assert reasoning.get(
        reasoning_run.id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert agent_store.list_runs(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert agent_store.list_events(
        run_id=agent_run_id,
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert app.state.auth_store.list_audit_events(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert app.state.auth_store.list_sessions(
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    context = app.state.answer_context_builder.build(
        AnswerContextRequest(query="owner workspace source"),
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert context.sources == []
    assert context.omitted == []
    citation_result = app.state.citation_validator.validate(
        CitationValidationRequest(
            answer="No source citation is available in this workspace.",
            manifest_sha256=context.manifest_sha256,
            sources=context.sources,
        ),
        workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert citation_result.citation_count == 0
    assert citation_result.checks == []

    with pytest.raises(LookupError, match="Knowledge record not found"):
        app.state.evidence_independence_engine.analyze(
            IndependenceQuery(knowledge_ids=[record.id]),
            workspace_id=unknown_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )
