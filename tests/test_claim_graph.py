import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.models import ClaimNode, ClaimRelation, KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID
from humanity_os.store import KnowledgeStore


def _claim_record(client, title="Source record"):
    response = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": title,
        "content": "A source record containing one atomic proposition.",
        "sources": [{"id": "source-1", "uri": "https://example.org/primary"}],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "Evidence excerpt.",
        }],
    })
    assert response.status_code == 201
    return response.json()


def _create_claim(client, knowledge_id, statement):
    return client.post("/v1/claims", json={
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



# Existing API behavior tests explicitly opt into the isolated, loopback-only
# anonymous mode. Production create_app() remains authenticated by default.
def create_app(*args, **kwargs):
    kwargs["allow_unauthenticated_local"] = True
    return _create_app(*args, **kwargs)


class TestClient(_TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)


def test_claim_node_is_atomic_and_grounded_in_existing_knowledge_evidence(tmp_path):
    client = TestClient(create_app(str(tmp_path / "claims.sqlite3")))
    record = _claim_record(client)
    created = _create_claim(client, record["id"], "The subject has the property.")
    assert created.status_code == 201
    claim = created.json()
    assert claim["knowledge_id"] == record["id"]
    assert claim["evidence_ids"] == ["evidence-1"]
    assert claim["polarity"] == "affirmed"
    assert claim["actor"] == "system"
    assert client.get(f"/v1/claims/{claim['id']}").json()["statement"] == claim["statement"]
    assert client.get("/v1/claims", params={"knowledge_id": record["id"]}).json()[0]["id"] == claim["id"]


def test_claim_requires_claim_knowledge_and_declared_evidence(tmp_path):
    client = TestClient(create_app(str(tmp_path / "claim-validation.sqlite3")))
    document = client.post("/v1/knowledge", json={
        "kind": "document", "title": "Not a claim", "content": "Document body"
    }).json()
    not_claim = client.post("/v1/claims", json={
        "knowledge_id": document["id"], "statement": "A proposition"
    })
    assert not_claim.status_code == 422

    record = _claim_record(client)
    missing_evidence = client.post("/v1/claims", json={
        "knowledge_id": record["id"],
        "statement": "A proposition",
        "evidence_ids": ["not-declared"],
    })
    assert missing_evidence.status_code == 422

    missing_record = client.post("/v1/claims", json={
        "knowledge_id": "missing",
        "statement": "A proposition",
    })
    assert missing_record.status_code == 404


def test_claim_relations_are_typed_symmetric_for_contradictions_and_deduplicated(tmp_path):
    client = TestClient(create_app(str(tmp_path / "claim-relations.sqlite3")))
    record = _claim_record(client)
    first = _create_claim(client, record["id"], "The system is available.").json()
    second = _create_claim(client, record["id"], "The system is unavailable.").json()

    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "contradicts",
        "rationale": "The propositions cannot both hold in the same scope.",
    })
    assert relation.status_code == 201
    stored = relation.json()
    assert stored["source_claim_id"] == min(first["id"], second["id"])
    assert stored["target_claim_id"] == max(first["id"], second["id"])

    reversed_duplicate = client.post("/v1/claim-relations", json={
        "source_claim_id": second["id"],
        "target_claim_id": first["id"],
        "relation": "contradicts",
        "rationale": "Same undirected contradiction.",
    })
    assert reversed_duplicate.status_code == 409
    assert client.get(
        "/v1/claim-relations", params={"claim_id": first["id"]}
    ).json()[0]["id"] == stored["id"]


def test_claim_relations_require_existing_distinct_claims(tmp_path):
    client = TestClient(create_app(str(tmp_path / "claim-relations.sqlite3")))
    record = _claim_record(client)
    claim = _create_claim(client, record["id"], "A claim.").json()
    self_relation = client.post("/v1/claim-relations", json={
        "source_claim_id": claim["id"],
        "target_claim_id": claim["id"],
        "relation": "supports",
        "rationale": "Invalid self-edge.",
    })
    assert self_relation.status_code == 422

    missing = client.post("/v1/claim-relations", json={
        "source_claim_id": claim["id"],
        "target_claim_id": "missing",
        "relation": "supports",
        "rationale": "Target is absent.",
    })
    assert missing.status_code == 404


def test_claims_and_relations_are_append_only_and_backup_safe(tmp_path):
    database = tmp_path / "claims.sqlite3"
    backup = tmp_path / "claims-backup.sqlite3"
    safety = tmp_path / "claims-safety.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client)
    first = _create_claim(client, record["id"], "Claim one.").json()
    second = _create_claim(client, record["id"], "Claim two.").json()
    edge = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "depends_on",
        "rationale": "Claim two depends on claim one.",
    }).json()

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE claims SET payload = '{}' WHERE id = ?", (first["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM claims WHERE id = ?", (first["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE claim_relations SET payload = '{}' WHERE id = ?", (edge["id"],)
            )

    store = KnowledgeStore(database)
    store.backup(backup)
    assert store.verify_backup(backup) == 1
    restored = TestClient(create_app(str(backup)))
    assert len(restored.get("/v1/claims").json()) == 2
    assert len(restored.get("/v1/claim-relations").json()) == 1
    assert store.restore(backup, safety) == 1
    assert len(TestClient(create_app(str(database))).get("/v1/claims").json()) == 2


def test_claim_graph_prevents_deleting_knowledge_with_claims(tmp_path):
    client = TestClient(create_app(str(tmp_path / "claims.sqlite3")))
    record = _claim_record(client)
    claim = _create_claim(client, record["id"], "A grounded claim.").json()
    assert claim["id"]
    assert client.delete(f"/v1/knowledge/{record['id']}").status_code == 409
    assert client.get(f"/v1/knowledge/{record['id']}").status_code == 200


def test_restore_initializes_claim_graph_schema_from_legacy_backup(tmp_path):
    database = tmp_path / "active.sqlite3"
    backup = tmp_path / "legacy.sqlite3"
    safety = tmp_path / "safety.sqlite3"
    client = TestClient(create_app(str(database)))
    _claim_record(client)
    KnowledgeStore(database).backup(backup)
    with sqlite3.connect(backup) as connection:
        connection.execute("DROP TRIGGER claims_no_update")
        connection.execute("DROP TRIGGER claims_no_delete")
        connection.execute("DROP TRIGGER claim_relations_no_update")
        connection.execute("DROP TRIGGER claim_relations_no_delete")
        connection.execute("DROP TABLE claim_relations")
        connection.execute("DROP TABLE claims")

    assert KnowledgeStore(database).restore(backup, safety) == 1
    restored = TestClient(create_app(str(database)))
    assert restored.get("/v1/claims").status_code == 200
    assert restored.get("/v1/claim-relations").json() == []


def test_claim_dependency_cycles_are_rejected(tmp_path):
    client = TestClient(create_app(str(tmp_path / "claim-cycles.sqlite3")))
    record = _claim_record(client)
    first = _create_claim(client, record["id"], "First proposition.").json()
    second = _create_claim(client, record["id"], "Second proposition.").json()

    forward = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "depends_on",
        "rationale": "First depends on second.",
    })
    assert forward.status_code == 201

    cycle = client.post("/v1/claim-relations", json={
        "source_claim_id": second["id"],
        "target_claim_id": first["id"],
        "relation": "depends_on",
        "rationale": "Would create a dependency cycle.",
    })
    assert cycle.status_code == 422


def test_claim_graph_store_rejects_cross_workspace_parents_and_edges(tmp_path):
    database = tmp_path / "claim-graph-store-scope.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client)
    first = _create_claim(client, record["id"], "First scoped claim.").json()
    second = _create_claim(client, record["id"], "Second scoped claim.").json()

    graph = ClaimGraphStore(database)
    foreign_workspace = "workspace:not-the-parent"
    claim_node = ClaimNode.model_validate(first)
    with pytest.raises(ValueError, match="same workspace"):
        graph.create_claim(
            claim_node.model_copy(update={"id": "foreign-workspace-claim"}),
            workspace_id=foreign_workspace,
        )
    with pytest.raises(PermissionError, match="only to their author"):
        graph.create_claim(
            claim_node.model_copy(update={"id": "foreign-author-claim"}),
            actor_id="principal:not-the-author",
        )

    relation = ClaimRelation(
        source_claim_id=first["id"],
        target_claim_id=second["id"],
        relation="supports",
        rationale="Both endpoints must be scoped to the relation workspace.",
        actor="system",
    )
    with pytest.raises(ValueError, match="same workspace"):
        graph.create_relation(relation, workspace_id=foreign_workspace)

    assert client.get("/v1/claims").status_code == 200
    assert client.get("/v1/claim-relations").json() == []

    # Read paths must preserve the same fail-closed workspace boundary.
    assert graph.get_claim(first["id"], workspace_id=None) is None
    assert graph.get_claim(first["id"], workspace_id="workspace:unknown") is None
    owner_claim_ids = {
        claim.id for claim in graph.list_claims(workspace_id=None)
    }
    assert owner_claim_ids == set()
    assert graph.list_claims(workspace_id="workspace:unknown") == []

    graph.create_relation(relation)
    assert graph.list_relations(workspace_id=None) == []
    assert graph.list_relations(workspace_id="workspace:unknown") == []

def test_claim_graph_reads_and_relations_are_isolated_by_workspace(tmp_path):
    database = tmp_path / "claim-graph-workspaces.sqlite3"
    create_app(str(database))
    local_workspace = "workspace:claim-local"
    foreign_workspace = "workspace:claim-foreign"
    with sqlite3.connect(database) as connection:
        for workspace_id, slug, name in (
            (local_workspace, "claim-local", "Claim Local"),
            (foreign_workspace, "claim-foreign", "Claim Foreign"),
        ):
            connection.execute(
                """INSERT INTO workspaces(
                       id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
                   ) VALUES (?, ?, ?, 'personal', 'private', ?, '2026-12-16T00:00:00+00:00')""",
                (workspace_id, slug, name, OWNER_PRINCIPAL_ID),
            )
    knowledge = KnowledgeStore(database)
    graph = ClaimGraphStore(database)

    local_record = KnowledgeRecord(
        kind="claim", title="Local source", content="Local workspace proposition.",
        visibility="public",
    )
    foreign_record = KnowledgeRecord(
        kind="claim", title="Foreign source", content="Foreign workspace proposition.",
        visibility="public",
    )
    knowledge.create(
        local_record, workspace_id=local_workspace, actor_id=None, actor_kind="system"
    )
    knowledge.create(
        foreign_record, workspace_id=foreign_workspace, actor_id=None, actor_kind="system"
    )

    local_claim = ClaimNode(
        knowledge_id=local_record.id, statement="Local claim.", actor="system"
    )
    foreign_claim = ClaimNode(
        knowledge_id=foreign_record.id, statement="Foreign claim.", actor="system"
    )
    graph.create_claim(local_claim, workspace_id=local_workspace, actor_id=None)
    graph.create_claim(foreign_claim, workspace_id=foreign_workspace, actor_id=None)

    # Create a second foreign claim so the relation has valid same-workspace endpoints.
    second_foreign_claim = ClaimNode(
        knowledge_id=foreign_record.id, statement="Second foreign claim.", actor="system"
    )
    graph.create_claim(
        second_foreign_claim, workspace_id=foreign_workspace, actor_id=None
    )
    foreign_relation = ClaimRelation(
        source_claim_id=foreign_claim.id,
        target_claim_id=second_foreign_claim.id,
        relation="supports",
        rationale="Foreign-workspace relation.",
        actor="system",
    )
    graph.create_relation(
        foreign_relation, workspace_id=foreign_workspace, actor_id=None
    )

    assert graph.get_claim(
        foreign_claim.id, workspace_id=local_workspace
    ) is None
    assert graph.list_claims(
        knowledge_id=foreign_record.id, workspace_id=local_workspace
    ) == []
    assert graph.list_relations(
        claim_id=foreign_claim.id, workspace_id=local_workspace
    ) == []
    assert graph.list_relations(workspace_id=local_workspace) == []
    assert graph.get_claim(
        foreign_claim.id, workspace_id="workspace:unknown"
    ) is None

    assert graph.get_claim(
        foreign_claim.id, workspace_id=foreign_workspace
    ) == foreign_claim
    assert [item.id for item in graph.list_relations(
        claim_id=foreign_claim.id, workspace_id=foreign_workspace
    )] == [foreign_relation.id]

    cross_workspace_relation = ClaimRelation(
        source_claim_id=local_claim.id,
        target_claim_id=foreign_claim.id,
        relation="supports",
        rationale="Must not connect claims from different workspaces.",
        actor="system",
    )
    with pytest.raises(sqlite3.IntegrityError):
        graph.create_relation(
            cross_workspace_relation, workspace_id=local_workspace, actor_id=None
        )


def test_claim_graph_reads_fail_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "claim-graph-missing-authorship.sqlite3"
    _create_app(str(database))
    knowledge = KnowledgeStore(database)
    graph = ClaimGraphStore(database)
    record = KnowledgeRecord(
        kind="claim",
        title="Private source",
        content="Private source must not be exposed without authorship metadata.",
        visibility="private",
    )
    knowledge.create(record)
    first = ClaimNode(knowledge_id=record.id, statement="First private claim.", actor="system")
    second = ClaimNode(knowledge_id=record.id, statement="Second private claim.", actor="system")
    graph.create_claim(first)
    graph.create_claim(second)
    relation = ClaimRelation(
        source_claim_id=first.id,
        target_claim_id=second.id,
        relation="supports",
        rationale="Private relation.",
        actor="system",
    )
    graph.create_relation(relation)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert graph.get_claim(first.id, principal_id=OWNER_PRINCIPAL_ID) is None
    assert graph.list_claims(principal_id=OWNER_PRINCIPAL_ID) == []
    assert graph.list_relations(principal_id=OWNER_PRINCIPAL_ID) == []


def test_claim_relation_creation_fails_closed_without_current_schema_authorship_registry(tmp_path):
    database = tmp_path / "claim-relation-missing-authorship.sqlite3"
    _create_app(str(database))
    knowledge = KnowledgeStore(database)
    graph = ClaimGraphStore(database)
    record = KnowledgeRecord(
        kind="claim",
        title="Workspace-visible source",
        content="A workspace-visible source still requires intact authorship metadata.",
        visibility="public",
    )
    knowledge.create(record)
    first = ClaimNode(knowledge_id=record.id, statement="First public claim.", actor="system")
    second = ClaimNode(knowledge_id=record.id, statement="Second public claim.", actor="system")
    graph.create_claim(first)
    graph.create_claim(second)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")
        assert connection.execute("SELECT COUNT(*) FROM claim_relations").fetchone()[0] == 0

    relation = ClaimRelation(
        source_claim_id=first.id,
        target_claim_id=second.id,
        relation="supports",
        rationale="The relation must not be persisted without current-schema authorship metadata.",
        actor="system",
    )
    with pytest.raises(PermissionError, match="without resource authorship metadata"):
        graph.create_relation(relation)

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM claim_relations").fetchone()[0] == 0



def test_claim_relation_reads_fail_closed_when_authorship_is_missing(tmp_path):
    database = tmp_path / "claim-relation-orphan-authorship.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, "Workspace-visible source")
    first = _create_claim(client, record["id"], "First public claim.").json()
    second = _create_claim(client, record["id"], "Second public claim.").json()
    relation_response = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "Every graph resource needs its own authorship record.",
    })
    assert relation_response.status_code == 201
    relation_id = relation_response.json()["id"]
    graph = ClaimGraphStore(database)

    # Public knowledge visibility must not compensate for a missing relation
    # or endpoint-claim authorship row in a migrated workspace database.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (relation_id,),
        )
    assert graph.list_relations(principal_id=OWNER_PRINCIPAL_ID) == []

    # Restore a valid edge, then remove one endpoint's authorship metadata.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES ('claim_relations', ?, 'workspace:local-owner',
                         'system', NULL, 'workspace', '2026-12-24T00:00:00+00:00')""",
            (relation_id,),
        )
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (first["id"],),
        )
    assert graph.list_relations(principal_id=OWNER_PRINCIPAL_ID) == []
