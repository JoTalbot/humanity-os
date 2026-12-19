import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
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


def test_claim_graph_writes_require_explicit_workspace_before_database_access(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import ClaimNode, ClaimRelation

    store = ClaimGraphStore(tmp_path / "unscoped-claim-graph.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Unscoped claim graph writes must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    now = datetime.now(UTC)
    claim = ClaimNode.model_construct(
        id="claim-test", knowledge_id="knowledge-test", created_at=now
    )
    relation = ClaimRelation.model_construct(
        id="relation-test", source_claim_id="claim-a", target_claim_id="claim-b",
        relation="supports", created_at=now,
    )

    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.create_claim(claim, workspace_id=None, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.create_relation(relation, workspace_id=None, actor_id=OWNER_PRINCIPAL_ID)


def test_claim_graph_reads_require_explicit_workspace_and_reject_explicit_null(
    tmp_path, monkeypatch
):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import ClaimNode

    database = tmp_path / "claim-graph-read-scope.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client)
    claim = _create_claim(client, record["id"], "Owner-scoped claim.").json()
    store = ClaimGraphStore(database)

    # Omitted scope is a safe owner-workspace read, not an unfiltered query.
    assert store.get_claim(claim["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == ClaimNode.model_validate(claim)
    assert [item.id for item in store.list_claims(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [claim["id"]]
    assert store.list_relations(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []

    def unexpected_database_access():
        raise AssertionError("Explicit-null claim graph reads must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.get_claim(claim["id"], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.list_claims(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.list_relations(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)


def test_claim_graph_hides_private_knowledge_from_reads_without_principal(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "private-claim-source.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, title="Private source record")
    first = _create_claim(client, record["id"], "Private proposition one.").json()
    second = _create_claim(client, record["id"], "Private proposition two.").json()
    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "Private source relation.",
    })
    assert relation.status_code == 201

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'private' WHERE id = ?",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private'
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )

    store = ClaimGraphStore(database)
    # A system/anonymous caller without an initiating principal must not bypass
    # the private-source predicate in any claim graph read path.
    assert store.get_claim(first["id"], principal_id=None, workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.list_claims(principal_id=None, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list_relations(principal_id=None, workspace_id=OWNER_WORKSPACE_ID) == []

    # The recorded human author retains access to their own private source.
    assert store.get_claim(first["id"], principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) is not None
    assert [item.id for item in store.list_claims(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)] == [
        second["id"], first["id"]
    ]
    assert [item.id for item in store.list_relations(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)] == [
        relation.json()["id"]
    ]

    # A real, active Admin member of the same workspace must still not
    # inherit access to another human's personal-private source.

    other_principal = "principal:another-human"
    created_at = "2026-12-17T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Another human', 'active', ?)""",
            (other_principal, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', ?)""",
            ("membership:another-human", OWNER_WORKSPACE_ID, other_principal, created_at),
        )

    assert store.get_claim(first["id"], principal_id=other_principal, workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.list_claims(principal_id=other_principal, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list_relations(principal_id=other_principal, workspace_id=OWNER_WORKSPACE_ID) == []


def test_claim_graph_fails_closed_when_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "missing-authorship-registry.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, title="Registry-missing source")
    first = _create_claim(client, record["id"], "Private proposition one.").json()
    second = _create_claim(client, record["id"], "Private proposition two.").json()
    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "Private source relation.",
    })
    assert relation.status_code == 201

    # Simulate an incomplete/legacy database where the authorship registry is
    # unavailable. Claim reads must not silently skip private-source filtering.
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    from humanity_os.claim_graph import ClaimGraphStore

    store = ClaimGraphStore(database)
    assert store.get_claim(first["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) is None
    assert store.list_claims(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list_relations(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []



def test_claim_graph_writes_fail_closed_when_authorship_registry_is_missing(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import ClaimNode, ClaimRelation

    database = tmp_path / "missing-authorship-write.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client)
    first = _create_claim(client, record["id"], "First proposition.").json()
    second = _create_claim(client, record["id"], "Second proposition.").json()

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    store = ClaimGraphStore(database)
    new_claim = ClaimNode.model_validate(first).model_copy(update={"id": "claim-without-authorship"})
    with pytest.raises(RuntimeError, match="Claim authorship registry is required"):
        store.create_claim(new_claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    new_relation = ClaimRelation.model_validate({
        "id": "relation-without-authorship",
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "actor": "system",
        "created_at": first["created_at"],
        "rationale": "Must not persist without authorship metadata.",
    })
    with pytest.raises(RuntimeError, match="Claim authorship registry is required"):
        store.create_relation(new_relation, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claims WHERE id = 'claim-without-authorship'"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = 'relation-without-authorship'"
        ).fetchone()[0] == 0



def test_claim_graph_respects_authorship_visibility_even_if_legacy_visibility_disagrees(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "authorship-visibility-authority.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, title="Private by authorship only")
    claim = _create_claim(client, record["id"], "Private by authorship.").json()
    other = _create_claim(client, record["id"], "Second private proposition.").json()
    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": claim["id"],
        "target_claim_id": other["id"],
        "relation": "supports",
        "rationale": "Private source relation.",
    })
    assert relation.status_code == 201

    with sqlite3.connect(database) as connection:
        # Simulate inconsistent legacy metadata: the legacy column says shared,
        # while the canonical authorship registry marks the source personal-private.
        connection.execute(
            "UPDATE knowledge SET visibility = 'shared' WHERE id = ?",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'personal_private'
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )

    store = ClaimGraphStore(database)
    assert store.get_claim(claim["id"], principal_id=None, workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.list_claims(principal_id=None, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list_relations(principal_id=None, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.get_claim(claim["id"], principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) is not None
    assert [item.id for item in store.list_relations(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)] == [
        relation.json()["id"]
    ]

    # An unregistered source must not become readable merely because the legacy
    # visibility column happens to be non-private.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )
    assert store.get_claim(claim["id"], principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.list_claims(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list_relations(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) == []



def test_claim_graph_rejects_cross_workspace_sources_and_relation_endpoints(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import ClaimNode, ClaimRelation
    from humanity_os.schema import OWNER_PRINCIPAL_ID, record_resource_authorship

    database = tmp_path / "claim-graph-cross-workspace.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client)
    first = _create_claim(client, record["id"], "First proposition.").json()
    second = _create_claim(client, record["id"], "Second proposition.").json()
    store = ClaimGraphStore(database)
    other_workspace = "workspace:other"

    foreign_source_claim = ClaimNode.model_validate(first).model_copy(
        update={"id": "claim-cross-workspace-source"}
    )
    with pytest.raises(ValueError, match="source must belong to the selected workspace"):
        store.create_claim(foreign_source_claim, workspace_id=other_workspace, actor_id=OWNER_PRINCIPAL_ID)

    relation_response = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "A relation in the owner's workspace.",
    })
    assert relation_response.status_code == 201
    relation = ClaimRelation.model_validate(relation_response.json()).model_copy(
        update={"id": "relation-cross-workspace-write", "relation": "depends_on"}
    )
    with pytest.raises(ValueError, match="endpoints must belong to the selected workspace"):
        store.create_relation(relation, workspace_id=other_workspace, actor_id=OWNER_PRINCIPAL_ID)

    # Simulate a legacy/corrupt row inserted without the workspace relationship
    # triggers. Reads must still refuse to return an edge whose endpoint claims
    # belong to a different workspace than the edge itself.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'other', 'Other workspace', 'shared', 'private', ?, ?)""",
            (other_workspace, OWNER_PRINCIPAL_ID, first["created_at"]),
        )
        connection.execute(
            "DROP TRIGGER validate_claim_relations_source_claim_id_insert_workspace"
        )
        connection.execute(
            "DROP TRIGGER validate_claim_relations_target_claim_id_insert_workspace"
        )
        connection.execute(
            """INSERT INTO claim_relations(
                   id, source_claim_id, target_claim_id, relation, created_at, payload, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                relation.id,
                relation.source_claim_id,
                relation.target_claim_id,
                relation.relation,
                relation.created_at.isoformat(),
                relation.model_dump_json(),
                other_workspace,
            ),
        )
        assert record_resource_authorship(
            connection,
            resource_type="claim_relations",
            resource_id=relation.id,
            workspace_id=other_workspace,
            actor_kind="system",
            actor_id=None,
            visibility="workspace",
            created_at=relation.created_at.isoformat(),
        )

    assert store.list_relations(workspace_id=other_workspace, principal_id=OWNER_PRINCIPAL_ID) == []


def test_claim_creation_enforces_and_inherits_private_knowledge_authorship(tmp_path):
    from datetime import UTC, datetime

    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import ClaimNode
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "private-claim-create.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, title="Private claim source")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'private' WHERE id = ?",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private'
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:claim-outsider', 'human', 'Claim outsider', 'active', 'now')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:claim-outsider', ?, 'principal:claim-outsider',
                   'admin', 'active', 'now'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    store = ClaimGraphStore(database)
    created_at = datetime.now(UTC)
    outsider_claim = ClaimNode.model_construct(
        id="claim:private-outsider",
        knowledge_id=record["id"],
        statement="An outsider must not attach a claim to this source.",
        subject="Private subject",
        predicate="has property",
        object="restricted",
        scope="test",
        polarity="affirmed",
        modality="asserted",
        temporal_scope="2026",
        evidence_ids=["evidence-1"],
        actor="system",
        created_at=created_at,
    )
    with pytest.raises(ValueError, match="visible to the principal"):
        store.create_claim(outsider_claim, actor_id="principal:claim-outsider", workspace_id=OWNER_WORKSPACE_ID)

    author_claim = outsider_claim.model_copy(update={"id": "claim:private-author"})
    store.create_claim(author_claim, actor_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT visibility, actor_kind, actor_id
               FROM resource_authorship
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (author_claim.id,),
        ).fetchone()
    assert row == ("personal_private", "human", OWNER_PRINCIPAL_ID)
    assert store.get_claim(author_claim.id, principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) is not None
    assert store.get_claim(author_claim.id, principal_id="principal:claim-outsider", workspace_id=OWNER_WORKSPACE_ID) is None


def test_claim_relation_inherits_personal_private_endpoint_authorship(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "private-relation-authorship.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, title="Private relation source")
    first = _create_claim(client, record["id"], "First private proposition.").json()
    second = _create_claim(client, record["id"], "Second private proposition.").json()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE knowledge SET visibility = 'shared' WHERE id = ?""",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'personal_private'
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )

    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "A relation derived from a personal-private source.",
    })
    assert relation.status_code == 201

    with sqlite3.connect(database) as connection:
        authorship = connection.execute(
            """SELECT visibility, actor_kind, actor_id FROM resource_authorship
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (relation.json()["id"],),
        ).fetchone()
    assert authorship == ("personal_private", "human", OWNER_PRINCIPAL_ID)

    store = ClaimGraphStore(database)
    assert store.list_relations(principal_id=None, workspace_id=OWNER_WORKSPACE_ID) == []
    assert [item.id for item in store.list_relations(
        principal_id=OWNER_PRINCIPAL_ID
    , workspace_id=OWNER_WORKSPACE_ID)] == [relation.json()["id"]]



def test_private_claim_relation_creation_rejects_non_author_without_side_effects(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.models import ClaimRelation
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "private-relation-outsider.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, title="Private relation source")
    first = _create_claim(client, record["id"], "First private proposition.").json()
    second = _create_claim(client, record["id"], "Second private proposition.").json()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE knowledge SET visibility = 'shared' WHERE id = ?""",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'personal_private'
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:relation-outsider', 'human', 'Relation outsider', 'active', 'now')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:relation-outsider', 'workspace:local-owner',
                   'principal:relation-outsider', 'admin', 'active', 'now'
               )"""
        )

    store = ClaimGraphStore(database)
    relation = ClaimRelation.model_validate({
        "id": "relation:private-outsider",
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "actor": "owner",
        "created_at": first["created_at"],
        "rationale": "A non-author must not connect private claims.",
    })

    with pytest.raises(ValueError, match="visible to the principal"):
        store.create_relation(relation, actor_id="principal:relation-outsider", workspace_id=OWNER_WORKSPACE_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?",
            (relation.id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claim_relations' AND resource_id = ?",
            (relation.id,),
        ).fetchone()[0] == 0

    author_relation = relation.model_copy(update={"id": "relation:private-author"})
    store.create_relation(author_relation, actor_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)
    with sqlite3.connect(database) as connection:
        authorship = connection.execute(
            """SELECT visibility, actor_kind, actor_id FROM resource_authorship
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (author_relation.id,),
        ).fetchone()
    assert authorship == ("personal_private", "human", OWNER_PRINCIPAL_ID)
    assert store.list_relations(principal_id=None, workspace_id=OWNER_WORKSPACE_ID) == []
    assert [item.id for item in store.list_relations(
        principal_id=OWNER_PRINCIPAL_ID
    , workspace_id=OWNER_WORKSPACE_ID)] == [author_relation.id]


def test_claim_graph_reads_enforce_derived_resource_authorship_and_fail_closed(tmp_path):
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "derived-claim-authorship-reads.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _claim_record(client, title="Workspace-visible source")
    # Establish parent visibility before deriving claims. Otherwise both
    # claims correctly inherit the parent's initial private authorship.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'shared' WHERE id = ?",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )

    private_claim = _create_claim(
        client, record["id"], "A claim that becomes personal-private."
    ).json()
    public_claim = _create_claim(
        client, record["id"], "A workspace-visible claim."
    ).json()
    relation_response = client.post("/v1/claim-relations", json={
        "source_claim_id": private_claim["id"],
        "target_claim_id": public_claim["id"],
        "relation": "supports",
        "rationale": "A relation whose source claim is personal-private.",
    })
    assert relation_response.status_code == 201
    relation_id = relation_response.json()["id"]

    with sqlite3.connect(database) as connection:
        # Privacy is attached to the derived resources themselves.
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, private_claim["id"]),
        )
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, relation_id),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:derived-claim-outsider', 'human',
                       'Derived claim outsider', 'active', 'now')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:derived-claim-outsider', 'workspace:local-owner',
                   'principal:derived-claim-outsider', 'admin', 'active', 'now'
               )"""
        )

    store = ClaimGraphStore(database)
    outsider = "principal:derived-claim-outsider"
    assert store.get_claim(private_claim["id"], principal_id=outsider, workspace_id=OWNER_WORKSPACE_ID) is None
    assert [item.id for item in store.list_claims(principal_id=outsider, workspace_id=OWNER_WORKSPACE_ID)] == [
        public_claim["id"]
    ]
    assert store.list_relations(principal_id=outsider, workspace_id=OWNER_WORKSPACE_ID) == []

    assert store.get_claim(private_claim["id"], principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) is not None
    assert {item.id for item in store.list_claims(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)} == {
        private_claim["id"], public_claim["id"]
    }
    assert [item.id for item in store.list_relations(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)] == [
        relation_id
    ]

    # Missing derived-resource authorship hides the object even from its
    # former author; it must not fall back to the parent's workspace scope.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (private_claim["id"],),
        )
    assert store.get_claim(private_claim["id"], principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) is None
    assert [item.id for item in store.list_claims(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID)] == [
        public_claim["id"]
    ]
    assert store.list_relations(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) == []

def test_claim_graph_methods_reject_omitted_workspace_and_identity_before_sqlite(tmp_path, monkeypatch):
    from humanity_os.claim_graph import ClaimGraphStore

    store = ClaimGraphStore(tmp_path / "claim-graph-omitted-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Omitted scope must be rejected before opening SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    calls = [
        lambda: store.create_claim(None),
        lambda: store.create_claim(None, workspace_id=OWNER_WORKSPACE_ID),
        lambda: store.create_relation(None),
        lambda: store.create_relation(None, workspace_id=OWNER_WORKSPACE_ID),
        lambda: store.get_claim("claim:missing"),
        lambda: store.get_claim("claim:missing", workspace_id=OWNER_WORKSPACE_ID),
        lambda: store.list_claims(),
        lambda: store.list_claims(workspace_id=OWNER_WORKSPACE_ID),
        lambda: store.list_relations(),
        lambda: store.list_relations(workspace_id=OWNER_WORKSPACE_ID),
    ]
    for call in calls:
        with pytest.raises(TypeError):
            call()



@pytest.mark.parametrize("method_name", ["create_claim", "create_relation"])
@pytest.mark.parametrize("actor_id", [None, ""])
def test_claim_graph_writes_reject_missing_actor_before_database_access(
    tmp_path, monkeypatch, method_name, actor_id
):
    from humanity_os.claim_graph import ClaimGraphStore

    store = ClaimGraphStore(tmp_path / "claim-graph-missing-actor.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Missing actor identity must be rejected before opening SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    method = getattr(store, method_name)
    with pytest.raises(ValueError, match="explicit actor identity"):
        method(
            object(),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=actor_id,
        )



def test_claim_relation_route_rejects_known_foreign_workspace_claim_id(tmp_path):
    database = tmp_path / "claim-relation-foreign-parent.sqlite3"
    app = _create_app(str(database))
    client = TestClient(app)
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    client.headers.update({
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    })
    owner_record = _claim_record(client, title="Owner workspace claim source")
    owner_claim_response = _create_claim(
        client, owner_record["id"], "Claim known only in owner workspace."
    )
    assert owner_claim_response.status_code == 201
    foreign_claim_id = owner_claim_response.json()["id"]

    selected_workspace = "workspace:claim-relation-selected"
    created_at = "2026-12-19T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                selected_workspace,
                selected_workspace.replace(":", "-"),
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{selected_workspace}",
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": selected_workspace,
        "X-CSRF-Token": csrf_token,
    }
    selected_record = client.post(
        "/v1/knowledge",
        headers=selected_headers,
        json={
            "kind": "claim",
            "title": "Selected workspace claim source",
            "content": "A claim source in a different workspace.",
            "sources": [{"id": "source-1", "uri": "https://example.org/primary"}],
            "evidence": [{
                "id": "evidence-1",
                "source_id": "source-1",
                "relation": "supports",
                "excerpt": "Evidence excerpt.",
            }],
        },
    )
    assert selected_record.status_code == 201
    selected_claim = client.post(
        "/v1/claims",
        headers=selected_headers,
        json={
            "knowledge_id": selected_record.json()["id"],
            "statement": "Claim in selected workspace.",
            "evidence_ids": ["evidence-1"],
        },
    )
    assert selected_claim.status_code == 201

    response = client.post(
        "/v1/claim-relations",
        headers=selected_headers,
        json={
            "source_claim_id": selected_claim.json()["id"],
            "target_claim_id": foreign_claim_id,
            "relation": "supports",
            "rationale": "Must not connect a known claim from another workspace.",
        },
    )
    # Foreign-workspace resources are intentionally indistinguishable from missing IDs.
    assert response.status_code == 404
    assert client.get(
        "/v1/claim-relations", headers=selected_headers
    ).json() == []
    assert client.get(
        "/v1/claim-relations",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    ).json() == []



def test_claim_assessment_routes_reject_known_foreign_workspace_claim_id(tmp_path):
    database = tmp_path / "claim-assessment-foreign-parent.sqlite3"
    app = _create_app(str(database))
    client = TestClient(app)
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    client.headers.update({
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    })

    owner_record = _claim_record(client, title="Owner workspace assessment source")
    owner_claim_response = _create_claim(
        client, owner_record["id"], "Claim known only in owner workspace."
    )
    assert owner_claim_response.status_code == 201
    foreign_claim_id = owner_claim_response.json()["id"]

    selected_workspace = "workspace:claim-assessment-selected"
    created_at = "2026-12-19T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                selected_workspace,
                selected_workspace.replace(":", "-"),
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{selected_workspace}",
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": selected_workspace,
        "X-CSRF-Token": csrf_token,
    }
    payload = {
        "classification": "hypothesis",
        "rationale": "A foreign-workspace claim must not receive this assessment.",
    }

    create_response = client.post(
        f"/v1/claims/{foreign_claim_id}/assessments",
        headers=selected_headers,
        json=payload,
    )
    assert create_response.status_code == 404
    list_response = client.get(
        f"/v1/claims/{foreign_claim_id}/assessments",
        headers=selected_headers,
    )
    assert list_response.status_code == 404

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments"
        ).fetchone()[0] == 0
