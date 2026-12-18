import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.models import ClaimRelation
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_relation_creation_requires_authorship_of_private_claim_endpoints(tmp_path):
    database = tmp_path / "private-claim-relation-create.sqlite3"
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Workspace-visible source",
        "content": "Source for independently private derived claims.",
        "sources": [{"id": "source-1", "uri": "https://example.org/source"}],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "Supporting evidence.",
        }],
    })
    assert knowledge.status_code == 201
    knowledge_id = knowledge.json()["id"]

    def create_claim(statement):
        response = client.post("/v1/claims", json={
            "knowledge_id": knowledge_id,
            "statement": statement,
            "subject": "Private subject",
            "predicate": "has property",
            "object": statement,
            "scope": "test",
            "polarity": "affirmed",
            "modality": "asserted",
            "temporal_scope": "2026",
            "evidence_ids": ["evidence-1"],
        })
        assert response.status_code == 201
        return response.json()

    first = create_claim("First proposition.")
    second = create_claim("Second proposition.")
    outsider = "principal:private-claim-relation-outsider"
    with sqlite3.connect(database) as connection:
        # The parent remains workspace-visible. Only one derived claim is private.
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, first["id"]),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private claim outsider', 'active', 'now')""",
            (outsider,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'admin', 'active', 'now')""",
            ("membership:private-claim-relation-outsider", outsider),
        )

    store = ClaimGraphStore(database)
    relation = ClaimRelation.model_validate({
        "id": "relation:private-claim-outsider",
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "actor": "system",
        "created_at": first["created_at"],
        "rationale": "An outsider must not connect another author's private claim.",
    })

    with pytest.raises(ValueError, match="endpoints must belong"):
        store.create_relation(
            relation, workspace_id=OWNER_WORKSPACE_ID, actor_id=outsider
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?",
            (relation.id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claim_relations' AND resource_id = ?",
            (relation.id,),
        ).fetchone()[0] == 0

    # The actual claim author may create the edge, and the edge inherits privacy.
    store.create_relation(
        relation, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT visibility, actor_kind, actor_id FROM resource_authorship
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (relation.id,),
        ).fetchone()
    assert row == ("personal_private", "human", OWNER_PRINCIPAL_ID)


def test_claim_relation_api_records_private_authorship_from_private_endpoint(tmp_path):
    database = tmp_path / "private-claim-relation-api.sqlite3"
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Workspace-visible source",
        "content": "Source for independently private derived claims.",
        "sources": [{"id": "source-1", "uri": "https://example.org/source"}],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "Supporting evidence.",
        }],
    })
    assert knowledge.status_code == 201
    knowledge_id = knowledge.json()["id"]

    def create_claim(statement):
        response = client.post("/v1/claims", json={
            "knowledge_id": knowledge_id,
            "statement": statement,
            "subject": "Private subject",
            "predicate": "has property",
            "object": statement,
            "scope": "test",
            "polarity": "affirmed",
            "modality": "asserted",
            "temporal_scope": "2026",
            "evidence_ids": ["evidence-1"],
        })
        assert response.status_code == 201
        return response.json()

    first = create_claim("Private proposition.")
    second = create_claim("Workspace proposition.")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, first["id"]),
        )

    response = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "The API must preserve private endpoint visibility.",
    })
    assert response.status_code == 201
    relation_id = response.json()["id"]

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT visibility, actor_kind, actor_id FROM resource_authorship
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (relation_id,),
        ).fetchone()
    assert row == ("personal_private", "human", OWNER_PRINCIPAL_ID)

    # The API read path must not return the private relation to a different principal.
    assert ClaimGraphStore(database).list_relations(
        claim_id=first["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:unrelated-reader"
    ) == []


def test_claim_relation_api_fails_closed_when_endpoint_authorship_is_missing(tmp_path):
    database = tmp_path / "missing-claim-relation-authorship.sqlite3"
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Workspace-visible source",
        "content": "Source for claims whose authorship may be missing.",
        "sources": [{"id": "source-1", "uri": "https://example.org/source"}],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "Supporting evidence.",
        }],
    })
    assert knowledge.status_code == 201
    knowledge_id = knowledge.json()["id"]

    def create_claim(statement):
        response = client.post("/v1/claims", json={
            "knowledge_id": knowledge_id,
            "statement": statement,
            "subject": "Authorship subject",
            "predicate": "has property",
            "object": statement,
            "scope": "test",
            "polarity": "affirmed",
            "modality": "asserted",
            "temporal_scope": "2026",
            "evidence_ids": ["evidence-1"],
        })
        assert response.status_code == 201
        return response.json()

    source = create_claim("Source proposition.")
    target = create_claim("Target proposition.")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (source["id"],),
        )

    response = client.post("/v1/claim-relations", json={
        "source_claim_id": source["id"],
        "target_claim_id": target["id"],
        "relation": "supports",
        "rationale": "Missing endpoint authorship must fail closed.",
    })
    assert response.status_code == 404
    assert response.json()["detail"] == "Source claim not found"

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations"
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'claim_relations'"""
        ).fetchone()[0] == 0
