import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    EvidenceAssessment,
    KnowledgeRecord,
)


def test_assessment_writes_reject_explicit_null_workspace_without_side_effects(tmp_path):
    database = tmp_path / "assessment-null-workspace.sqlite3"
    app = create_app(str(database))
    knowledge = KnowledgeRecord(
        kind="observation",
        title="Assessment parent",
        content="Both assessment stores require an explicit workspace.",
    )
    app.state.knowledge_store.create(knowledge)
    claim = ClaimNode(
        knowledge_id=knowledge.id,
        statement="Assessment writes must remain workspace-scoped.",
        actor="owner",
    )
    app.state.claim_graph_store.create_claim(claim)

    claim_assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="hypothesis",
        rationale="Regression test for missing workspace scope.",
        actor="owner",
    )
    evidence_assessment = EvidenceAssessment(
        knowledge_id=knowledge.id,
        source_id="source:assessment-scope-test",
        stance="neutral",
        status="assessed",
        method="manual",
        notes="Regression test for missing workspace scope.",
        actor="owner",
    )

    with pytest.raises(PermissionError, match="explicit workspace"):
        app.state.claim_assessment_store.create(
            claim_assessment, workspace_id=None
        )
    with pytest.raises(PermissionError, match="explicit workspace"):
        app.state.evidence_assessment_store.create(
            evidence_assessment, workspace_id=None
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?",
            (claim_assessment.id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE id = ?",
            (evidence_assessment.id,),
        ).fetchone()[0] == 0
        for resource_type, resource_id in (
            ("claim_assessments", claim_assessment.id),
            ("evidence_assessments", evidence_assessment.id),
        ):
            assert connection.execute(
                """SELECT COUNT(*) FROM resource_authorship
                   WHERE resource_type = ? AND resource_id = ?""",
                (resource_type, resource_id),
            ).fetchone()[0] == 0

    # Omitted workspace continues to use the documented owner-workspace default.
    assert app.state.claim_assessment_store.create(claim_assessment).id == claim_assessment.id
    assert app.state.evidence_assessment_store.create(evidence_assessment).id == evidence_assessment.id
