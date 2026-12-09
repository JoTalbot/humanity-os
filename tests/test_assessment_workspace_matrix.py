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
