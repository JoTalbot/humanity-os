from __future__ import annotations

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.models import ClaimAssessment, ClaimRelation
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _client(database):
    return _TestClient(
        _create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )


def _knowledge(client):
    response = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Owner source",
        "content": "Owner workspace source for unknown-scope regression tests.",
        "sources": [{"id": "source-1", "uri": "https://example.org/source"}],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "Source excerpt.",
        }],
    })
    assert response.status_code == 201
    return response.json()


def _claim(client, knowledge_id, statement):
    response = client.post("/v1/claims", json={
        "knowledge_id": knowledge_id,
        "statement": statement,
        "subject": "Test subject",
        "predicate": "has property",
        "object": "value",
        "scope": "within the test fixture",
        "polarity": "affirmed",
        "modality": "asserted",
        "temporal_scope": "2026",
        "evidence_ids": ["evidence-1"],
    })
    assert response.status_code == 201
    return response.json()


def test_unknown_and_null_workspace_scopes_hide_claim_graph_and_assessments(tmp_path):
    database = tmp_path / "claim-graph-unknown-workspace.sqlite3"
    client = _client(database)
    knowledge = _knowledge(client)
    first = _claim(client, knowledge["id"], "First proposition.")
    second = _claim(client, knowledge["id"], "Second proposition.")
    graph = ClaimGraphStore(database)
    assessments = ClaimAssessmentStore(database)

    relation_response = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "Owner-scoped relation for isolation checks.",
    })
    assert relation_response.status_code == 201

    assessment = ClaimAssessment(
        claim_id=first["id"],
        classification="fact",
        rationale="Owner-scoped assessment for isolation checks.",
        actor="owner",
    )
    assessments.create(
        assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    unknown_workspace = "workspace:does-not-exist"
    for workspace_id in (None, unknown_workspace):
        assert graph.get_claim(
            first["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        ) is None
        assert graph.list_claims(
            knowledge_id=knowledge["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        ) == []
        assert graph.list_relations(
            claim_id=first["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        ) == []
        assert assessments.list_for_claim(
            first["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        ) == []
        assert assessments.latest_for_claims(
            [first["id"]], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID,
        ) == []


def test_unknown_and_null_workspace_scopes_reject_claim_graph_child_writes(tmp_path):
    database = tmp_path / "claim-graph-unknown-workspace-writes.sqlite3"
    client = _client(database)
    knowledge = _knowledge(client)
    first = _claim(client, knowledge["id"], "First proposition.")
    second = _claim(client, knowledge["id"], "Second proposition.")
    graph = ClaimGraphStore(database)
    assessments = ClaimAssessmentStore(database)
    unknown_workspace = "workspace:does-not-exist"

    owner_first = graph.get_claim(
        first["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert owner_first is not None
    foreign_claim = owner_first.model_copy(update={
        "id": "claim:unknown-workspace",
        "statement": "This claim must not be written.",
    })
    for workspace_id in (None, unknown_workspace):
        claim_error = "explicit workspace" if workspace_id is None else "selected workspace"
        with pytest.raises(ValueError, match=claim_error):
            graph.create_claim(
                foreign_claim,
                workspace_id=workspace_id,
                actor_id=OWNER_PRINCIPAL_ID,
            )

        relation_error = "explicit workspace" if workspace_id is None else "Both related claims"
        with pytest.raises(ValueError, match=relation_error):
            graph.create_relation(
                ClaimRelation(
                    source_claim_id=first["id"],
                    target_claim_id=second["id"],
                    relation="supports",
                    rationale="This relation must not be written.",
                    actor="owner",
                ),
                workspace_id=workspace_id,
                actor_id=OWNER_PRINCIPAL_ID,
            )

        assessment_error = "explicit workspace" if workspace_id is None else "Assessed claim"
        with pytest.raises(ValueError, match=assessment_error):
            assessments.create(
                ClaimAssessment(
                    claim_id=first["id"],
                    classification="fact",
                    rationale="This assessment must not be written.",
                    actor="owner",
                ),
                workspace_id=workspace_id,
                actor_id=OWNER_PRINCIPAL_ID,
            )

    assert len(graph.list_claims(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )) == 2
    assert graph.list_relations(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert assessments.list_for_claim(
        first["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
