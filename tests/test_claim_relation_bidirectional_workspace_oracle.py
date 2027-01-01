import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _assert_indistinguishable_not_found(actual, missing):
    assert actual.status_code == missing.status_code == 404
    assert actual.headers == missing.headers
    assert actual.content == missing.content


def test_claim_relation_history_is_not_an_oracle_in_either_workspace_direction(tmp_path):
    database = tmp_path / "claim-relation-bidirectional-oracle.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50971))
    foreign_workspace = "workspace:claim-relation-oracle-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'claim-relation-oracle-foreign', 'Claim Relation Oracle',
                         'shared', 'workspace', ?, '2027-01-01T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:claim-relation-oracle-foreign', ?, ?, 'owner',
                         'active', '2027-01-01T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    def create_relation(workspace_id: str, marker: str) -> list[str]:
        headers = {
            "X-Humanity-Workspace": workspace_id,
            "X-CSRF-Token": csrf_token,
        }
        knowledge = client.post(
            "/v1/knowledge",
            headers=headers,
            json={
                "kind": "claim",
                "title": f"{marker} source",
                "content": f"{marker} private workspace content",
                "sources": [{"id": "source", "uri": f"https://example.org/{marker}"}],
                "evidence": [{
                    "id": "evidence",
                    "source_id": "source",
                    "relation": "supports",
                    "excerpt": f"{marker} excerpt",
                }],
            },
        )
        assert knowledge.status_code == 201, knowledge.text

        claims = []
        for suffix in ("left", "right"):
            response = client.post(
                "/v1/claims",
                headers=headers,
                json={
                    "knowledge_id": knowledge.json()["id"],
                    "statement": f"{marker} {suffix} proposition",
                    "evidence_ids": ["evidence"],
                },
            )
            assert response.status_code == 201, response.text
            claims.append(response.json()["id"])

        relation = client.post(
            "/v1/claim-relations",
            headers=headers,
            json={
                "source_claim_id": claims[0],
                "target_claim_id": claims[1],
                "relation": "supports",
                "rationale": f"{marker} workspace-local relation",
            },
        )
        assert relation.status_code == 201, relation.text
        return claims

    owner_claim_ids = create_relation(OWNER_WORKSPACE_ID, "owner-only")
    foreign_claim_ids = create_relation(foreign_workspace, "foreign-only")

    # A known foreign claim ID must be indistinguishable from a missing
    # parent when relation history is queried from the other workspace.
    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}

    missing_claim_id = "claim:does-not-exist-in-either-workspace"

    foreign_from_owner = client.get(
        "/v1/claim-relations",
        params={"claim_id": foreign_claim_ids[0]},
        headers=owner_headers,
    )
    missing_from_owner = client.get(
        "/v1/claim-relations",
        params={"claim_id": missing_claim_id},
        headers=owner_headers,
    )
    _assert_indistinguishable_not_found(foreign_from_owner, missing_from_owner)
    assert foreign_claim_ids[0] not in foreign_from_owner.text
    assert "foreign-only" not in foreign_from_owner.text

    owner_from_foreign = client.get(
        "/v1/claim-relations",
        params={"claim_id": owner_claim_ids[0]},
        headers=foreign_headers,
    )
    missing_from_foreign = client.get(
        "/v1/claim-relations",
        params={"claim_id": missing_claim_id},
        headers=foreign_headers,
    )
    _assert_indistinguishable_not_found(owner_from_foreign, missing_from_foreign)
    assert owner_claim_ids[0] not in owner_from_foreign.text
    assert "owner-only" not in owner_from_foreign.text

    # Neither a pair of foreign IDs nor a mixed-workspace edge may be used
    # to probe relation existence or create cross-tenant relationships.
    for headers, source_id, target_id in (
        (owner_headers, *foreign_claim_ids),
        (foreign_headers, *owner_claim_ids),
        (owner_headers, owner_claim_ids[0], foreign_claim_ids[1]),
        (foreign_headers, foreign_claim_ids[0], owner_claim_ids[1]),
    ):
        attempted = client.post(
            "/v1/claim-relations",
            headers={**headers, "X-CSRF-Token": csrf_token},
            json={
                "source_claim_id": source_id,
                "target_claim_id": target_id,
                "relation": "supports",
                "rationale": "cross-workspace relation must not be observable or persisted",
            },
        )
        assert attempted.status_code == 404
        assert source_id not in attempted.text
        assert target_id not in attempted.text
        assert "owner-only" not in attempted.text
        assert "foreign-only" not in attempted.text

    # Rejected writes must leave each workspace's relation history unchanged.
    for headers, claim_id in (
        (owner_headers, owner_claim_ids[0]),
        (foreign_headers, foreign_claim_ids[0]),
    ):
        history = client.get(
            "/v1/claim-relations",
            params={"claim_id": claim_id},
            headers=headers,
        )
        assert history.status_code == 200
        assert len(history.json()) == 1

    # The same IDs remain readable when the matching workspace is selected.
    owner_history = client.get(
        "/v1/claim-relations",
        params={"claim_id": owner_claim_ids[0]},
        headers=owner_headers,
    )
    assert owner_history.status_code == 200, owner_history.text
    assert len(owner_history.json()) == 1

    foreign_history = client.get(
        "/v1/claim-relations",
        params={"claim_id": foreign_claim_ids[0]},
        headers=foreign_headers,
    )
    assert foreign_history.status_code == 200, foreign_history.text
    assert len(foreign_history.json()) == 1
