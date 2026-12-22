import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.models import ClaimNode, ClaimRelation


# These tests use the isolated loopback-only anonymous mode for fixture setup.
def create_app(*args, **kwargs):
    kwargs["allow_unauthenticated_local"] = True
    return _create_app(*args, **kwargs)


class TestClient(_TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)


def _create_claim(client, title, visibility="shared"):
    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": title,
        "content": "A claim-backed knowledge record.",
        "visibility": visibility,
    })
    assert knowledge.status_code == 201
    response = client.post("/v1/claims", json={
        "knowledge_id": knowledge.json()["id"],
        "statement": title,
    })
    assert response.status_code == 201
    return response.json()


def test_private_knowledge_claims_are_author_only_and_cannot_be_related_by_admin(
    tmp_path,
):
    database = tmp_path / "private-claim-graph.sqlite3"
    app = create_app(str(database))
    client = TestClient(app)
    admin_id = "principal:private-claim-graph-admin"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Workspace admin', 'active',
                       '2026-12-16T00:00:00+00:00')""",
            (admin_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'admin', 'active',
                         '2026-12-16T00:00:00+00:00')""",
            ("membership:private-claim-graph-admin", admin_id),
        )

    private_claim = _create_claim(client, "Private proposition", "private")
    public_claim = _create_claim(client, "Workspace proposition")

    graph = ClaimGraphStore(database)
    owner_id = "principal:local-owner"

    assert graph.get_claim(
        private_claim["id"],
        workspace_id="workspace:local-owner",
        principal_id=owner_id,
    ) is not None
    assert graph.get_claim(
        private_claim["id"],
        workspace_id="workspace:local-owner",
        principal_id=admin_id,
    ) is None
    assert [
        item.id for item in graph.list_claims(
            workspace_id="workspace:local-owner", principal_id=admin_id
        )
    ] == [public_claim["id"]]

    denied_relation = ClaimRelation(
        source_claim_id=private_claim["id"],
        target_claim_id=public_claim["id"],
        relation="supports",
        rationale="An administrator must not attach another author's private claim.",
        actor="system",
    )
    with pytest.raises(PermissionError, match="only by their author"):
        graph.create_relation(
            denied_relation,
            workspace_id="workspace:local-owner",
            actor_id=admin_id,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?",
            (denied_relation.id,),
        ).fetchone()[0] == 0

    owner_relation = ClaimRelation(
        source_claim_id=private_claim["id"],
        target_claim_id=public_claim["id"],
        relation="supports",
        rationale="The author may connect their own private claim.",
        actor="owner",
    )
    graph.create_relation(
        owner_relation,
        workspace_id="workspace:local-owner",
        actor_id=owner_id,
    )

    assert [item.id for item in graph.list_relations(
        workspace_id="workspace:local-owner", principal_id=owner_id
    )] == [owner_relation.id]
    assert graph.list_relations(
        workspace_id="workspace:local-owner", principal_id=admin_id
    ) == []
    assert graph.list_relations(
        claim_id=private_claim["id"],
        workspace_id="workspace:local-owner",
        principal_id=admin_id,
    ) == []


def test_claim_graph_operations_fail_closed_for_null_and_unknown_workspace_scopes(
    tmp_path,
):
    database = tmp_path / "claim-graph-null-scope.sqlite3"
    app = create_app(str(database))
    client = TestClient(app)

    private_claim_data = _create_claim(client, "Private claim for scope checks", "private")
    public_claim_data = _create_claim(client, "Shared claim for scope checks")
    private_claim = ClaimNode.model_validate(private_claim_data)
    public_claim = ClaimNode.model_validate(public_claim_data)
    graph = ClaimGraphStore(database)

    # Omitted scope retains the documented owner-workspace compatibility default.
    assert graph.get_claim(private_claim.id) is not None
    assert private_claim.id in {item.id for item in graph.list_claims()}

    assert graph.get_claim(
        private_claim.id, workspace_id=None, principal_id="principal:local-owner"
    ) is None
    assert graph.list_claims(
        workspace_id=None, principal_id="principal:local-owner"
    ) == []
    assert graph.list_relations(
        workspace_id=None, principal_id="principal:local-owner"
    ) == []

    unknown_workspace = "workspace:does-not-exist"
    assert graph.get_claim(
        private_claim.id, workspace_id=unknown_workspace,
        principal_id="principal:local-owner",
    ) is None
    assert graph.list_claims(
        workspace_id=unknown_workspace, principal_id="principal:local-owner"
    ) == []
    assert graph.list_relations(
        workspace_id=unknown_workspace, principal_id="principal:local-owner"
    ) == []

    relation = ClaimRelation(
        source_claim_id=private_claim.id,
        target_claim_id=public_claim.id,
        relation="supports",
        rationale="Scope checks must reject unscoped relation creation.",
        actor="owner",
    )
    with pytest.raises(PermissionError, match="explicit workspace"):
        graph.create_relation(
            relation, workspace_id=None, actor_id="principal:local-owner"
        )
    with pytest.raises(ValueError, match="same workspace"):
        graph.create_relation(
            relation, workspace_id=unknown_workspace,
            actor_id="principal:local-owner",
        )

    with pytest.raises(ValueError, match="same workspace"):
        graph.create_claim(
            private_claim, workspace_id=None, actor_id="principal:local-owner"
        )
    with pytest.raises(ValueError, match="same workspace"):
        graph.create_claim(
            private_claim, workspace_id=unknown_workspace,
            actor_id="principal:local-owner",
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?",
            (relation.id,),
        ).fetchone()[0] == 0
