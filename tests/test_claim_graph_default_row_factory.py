import sqlite3

from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.claim_graph import ClaimGraphStore


def _client(database):
    app = _create_app(str(database), allow_unauthenticated_local=True)
    return _TestClient(app, client=("127.0.0.1", 50000))


def test_claim_graph_read_session_accepts_default_sqlite_row_factory(tmp_path):
    database = tmp_path / "claim-default-row-factory.sqlite3"
    client = _client(database)
    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Default row factory",
        "content": "A grounded proposition.",
        "sources": [{"id": "source-1", "uri": "https://example.org/source"}],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "Supporting excerpt.",
        }],
    })
    assert knowledge.status_code == 201
    knowledge_id = knowledge.json()["id"]

    claims = []
    for statement in ("First proposition.", "Second proposition."):
        response = client.post("/v1/claims", json={
            "knowledge_id": knowledge_id,
            "statement": statement,
            "subject": "Subject",
            "predicate": "has property",
            "object": statement,
            "scope": "test fixture",
            "polarity": "affirmed",
            "modality": "asserted",
            "temporal_scope": "2026",
            "evidence_ids": ["evidence-1"],
        })
        assert response.status_code == 201
        claims.append(response.json())

    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": claims[0]["id"],
        "target_claim_id": claims[1]["id"],
        "relation": "supports",
        "rationale": "The first supports the second.",
    })
    assert relation.status_code == 201

    store = ClaimGraphStore(database)
    expected_claim = store.get_claim(claims[0]["id"])
    expected_claims = store.list_claims(knowledge_id)
    expected_relations = store.list_relations(claims[0]["id"])

    # sqlite3.connect() defaults to tuple rows (row_factory is None).
    with sqlite3.connect(database) as connection:
        assert connection.row_factory is None
        actual_claim = store.get_claim(claims[0]["id"], connection=connection)
        actual_claims = store.list_claims(knowledge_id, connection=connection)
        actual_relations = store.list_relations(
            claims[0]["id"], connection=connection
        )
        assert actual_claim == expected_claim
        assert actual_claims == expected_claims
        assert actual_relations == expected_relations
        assert connection.execute("SELECT 1").fetchone() == (1,)
        assert connection.row_factory is None
