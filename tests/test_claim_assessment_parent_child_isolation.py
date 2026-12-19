from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.models import ClaimAssessment
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _create_claim(client: TestClient, title: str) -> dict:
    knowledge = client.post(
        "/v1/knowledge",
        json={
            "kind": "claim",
            "title": title,
            "content": f"Knowledge backing {title}.",
        },
    )
    assert knowledge.status_code == 201
    response = client.post(
        "/v1/claims",
        json={
            "knowledge_id": knowledge.json()["id"],
            "statement": title,
        },
    )
    assert response.status_code == 201
    return response.json()


def _snapshot(database) -> dict:
    with sqlite3.connect(database) as connection:
        return {
            table: connection.execute(
                f'SELECT * FROM "{table}" ORDER BY 1'
            ).fetchall()
            for table in ("claims", "claim_assessments", "resource_authorship")
        }


def _assessment(claim_id: str, assessment_id: str) -> ClaimAssessment:
    return ClaimAssessment(
        id=assessment_id,
        claim_id=claim_id,
        actor="owner",
        assessed_at=datetime.now(UTC),
        classification="hypothesis",
        rationale=f"Assessment attached to {claim_id}.",
    )


def test_claim_assessment_ids_remain_bound_to_their_real_parent_claims(tmp_path):
    database = tmp_path / "claim-assessment-parent-child-isolation.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    first_claim = _create_claim(client, "First parent claim")
    sibling_claim = _create_claim(client, "Sibling parent claim")

    store = ClaimAssessmentStore(database)
    first_assessment = _assessment(first_claim["id"], "assessment:first-parent")
    sibling_assessment = _assessment(sibling_claim["id"], "assessment:sibling-parent")
    store.create(
        first_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    store.create(
        sibling_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    before = _snapshot(database)

    first_history = store.list_for_claim(
        first_claim["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    sibling_history = store.list_for_claim(
        sibling_claim["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert [item.id for item in first_history] == [first_assessment.id]
    assert [item.id for item in sibling_history] == [sibling_assessment.id]
    assert sibling_assessment.id not in {item.id for item in first_history}
    assert first_assessment.id not in {item.id for item in sibling_history}
    assert _snapshot(database) == before


def test_claim_assessment_child_is_not_visible_under_another_workspace_scope(tmp_path):
    database = tmp_path / "claim-assessment-workspace-parent-isolation.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    claim = _create_claim(client, "Workspace-bound claim")
    assessment = _assessment(claim["id"], "assessment:workspace-bound")
    store = ClaimAssessmentStore(database)
    store.create(
        assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    before = _snapshot(database)

    assert store.list_for_claim(
        claim["id"],
        workspace_id="workspace:unrelated",
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.latest_for_claims(
        [claim["id"]],
        workspace_id="workspace:unrelated",
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert _snapshot(database) == before
