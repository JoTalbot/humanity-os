import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.models import ClaimAssessment, EvidenceAssessment


def test_assessment_creates_reject_explicit_null_workspace_without_writes(tmp_path):
    database = tmp_path / "assessment-null-workspace.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50801))

    knowledge_response = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Scoped assessment parent",
        "content": "A valid parent record for assessment creation.",
        "sources": [{"id": "source-1", "uri": "https://example.org/null-scope"}],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "A bounded excerpt.",
        }],
    })
    assert knowledge_response.status_code == 201, knowledge_response.text
    knowledge_id = knowledge_response.json()["id"]

    claim_response = client.post("/v1/claims", json={
        "knowledge_id": knowledge_id,
        "statement": "A claim requiring an explicit workspace.",
        "evidence_ids": ["evidence-1"],
    })
    assert claim_response.status_code == 201, claim_response.text
    claim_id = claim_response.json()["id"]

    evidence = EvidenceAssessmentStore(database)
    evidence_assessment = EvidenceAssessment(
        knowledge_id=knowledge_id,
        source_id="source-1",
        evidence_id="evidence-1",
        stance="supports",
        status="assessed",
        method="manual",
        notes="Must not be written with an absent workspace.",
        actor="system",
    )
    with pytest.raises(ValueError, match="same workspace"):
        evidence.create(evidence_assessment, workspace_id=None)

    claims = ClaimAssessmentStore(database)
    claim_assessment = ClaimAssessment(
        claim_id=claim_id,
        classification="fact",
        rationale="Must not be written with an absent workspace.",
        actor="system",
    )
    with pytest.raises(ValueError, match="same workspace"):
        claims.create(claim_assessment, workspace_id=None)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE id = ?",
            (evidence_assessment.id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?",
            (claim_assessment.id,),
        ).fetchone()[0] == 0
