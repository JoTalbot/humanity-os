import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID


@pytest.mark.parametrize("damage", ["missing_registry", "invalid_v5_marker"])
def test_assessment_read_paths_fail_closed_on_damaged_authorship_history(tmp_path, damage):
    database = tmp_path / f"assessment-read-{damage}.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50801))

    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Assessment read integrity source",
        "content": "A source used to seed both assessment stores.",
        "sources": [{"id": "source", "uri": "https://example.org/assessment-read"}],
        "evidence": [{
            "id": "evidence",
            "source_id": "source",
            "relation": "supports",
            "excerpt": "A bounded excerpt for assessment history.",
        }],
    })
    assert knowledge.status_code == 201, knowledge.text
    knowledge_id = knowledge.json()["id"]

    claim = client.post("/v1/claims", json={
        "knowledge_id": knowledge_id,
        "statement": "A proposition with assessment history.",
        "evidence_ids": ["evidence"],
    })
    assert claim.status_code == 201, claim.text
    claim_id = claim.json()["id"]

    claim_assessment = client.post(
        f"/v1/claims/{claim_id}/assessments",
        json={"classification": "hypothesis", "rationale": "Seed claim history."},
    )
    assert claim_assessment.status_code == 201, claim_assessment.text

    evidence_assessment = client.post("/v1/evidence-assessments", json={
        "knowledge_id": knowledge_id,
        "source_id": "source",
        "evidence_id": "evidence",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Seed evidence history.",
    })
    assert evidence_assessment.status_code == 201, evidence_assessment.text

    claims = ClaimAssessmentStore(database)
    evidence = EvidenceAssessmentStore(database)

    with sqlite3.connect(database) as connection:
        if damage == "missing_registry":
            connection.execute("DROP TABLE resource_authorship")
        else:
            connection.execute(
                "UPDATE schema_migrations SET name = 'damaged_authorship_marker' WHERE version = 5"
            )

    readers = (
        lambda: claims.list_for_claim(claim_id),
        lambda: claims.latest_for_claims([claim_id]),
        lambda: evidence.list_for_knowledge(knowledge_id),
        lambda: evidence.latest_for_knowledge(knowledge_id),
    )
    for read in readers:
        with pytest.raises(PermissionError, match="valid resource authorship migration marker|resource authorship registry"):
            read()

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM claim_assessments").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM evidence_assessments").fetchone()[0] == 1
