from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _create_claim(client: TestClient, csrf: str, statement: str) -> dict:
    record = client.post(
        "/v1/knowledge",
        headers={"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
        json={
            "kind": "claim",
            "title": statement,
            "content": "A proposition with declared evidence.",
            "sources": [{"id": "source-1", "uri": "https://example.org/source"}],
            "evidence": [{
                "id": "evidence-1",
                "source_id": "source-1",
                "relation": "supports",
                "excerpt": "A bounded evidence excerpt.",
            }],
        },
    )
    assert record.status_code == 201
    claim = client.post(
        "/v1/claims",
        headers={"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
        json={
            "knowledge_id": record.json()["id"],
            "statement": statement,
            "evidence_ids": ["evidence-1"],
        },
    )
    assert claim.status_code == 201
    return claim.json()


def test_foreign_workspace_claim_parent_cannot_expose_assessments_or_relations(tmp_path):
    database = tmp_path / "foreign-claim-parent.sqlite3"
    app = create_app(str(database))
    second_workspace = "workspace:second-claim-private"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'second-claim-private', 'Second claim private', 'personal',
                         'private', ?, '2026-12-17T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-17T00:00:00+00:00')""",
            ("membership:owner:second-claim-private", second_workspace, OWNER_PRINCIPAL_ID),
        )

    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)
    first = _create_claim(client, csrf, "First private claim")
    second = _create_claim(client, csrf, "Second private claim")
    # Relation creation must use the same explicit workspace as both parent claims.
    relation = client.post(
        "/v1/claim-relations",
        headers={"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
        json={
            "source_claim_id": first["id"],
            "target_claim_id": second["id"],
            "relation": "depends_on",
            "rationale": "The second proposition depends on the first.",
        },
    )
    assert relation.status_code == 201

    assessment = client.post(
        f"/v1/claims/{first['id']}/assessments",
        headers={"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
        json={"classification": "hypothesis", "rationale": "Evidence remains incomplete."},
    )
    assert assessment.status_code == 201
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM claim_assessments"
        ).fetchone()[0]

    foreign_scope = {"X-Humanity-Workspace": second_workspace}
    assert client.get(f"/v1/claims/{first['id']}", headers=foreign_scope).status_code == 404
    assert client.get(
        f"/v1/claims/{first['id']}/assessments", headers=foreign_scope
    ).status_code == 404
    assert client.post(
        f"/v1/claims/{first['id']}/assessments",
        headers={**foreign_scope, "X-CSRF-Token": csrf},
        json={"classification": "fact", "rationale": "Must not be attached cross-workspace."},
    ).status_code == 404
    assert client.get(
        "/v1/claim-relations",
        params={"claim_id": first["id"]},
        headers=foreign_scope,
    ).status_code == 404
    assert client.post(
        "/v1/claim-relations",
        headers={**foreign_scope, "X-CSRF-Token": csrf},
        json={
            "source_claim_id": first["id"],
            "target_claim_id": "claim:foreign-target",
            "relation": "supports",
            "rationale": "Must not create an edge from a foreign parent.",
        },
    ).status_code == 404

    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT COUNT(*) FROM claim_assessments"
        ).fetchone()[0]
    assert after == before

    owner_scope = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    assert client.get(f"/v1/claims/{first['id']}", headers=owner_scope).status_code == 200
    assert client.get(
        f"/v1/claims/{first['id']}/assessments", headers=owner_scope
    ).json()[0]["id"] == assessment.json()["id"]
