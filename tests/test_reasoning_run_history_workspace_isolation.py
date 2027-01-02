"""HTTP-level non-oracle coverage for reasoning-run history across workspaces."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_reasoning_run_history_hides_foreign_run_ids_as_missing(tmp_path):
    database = tmp_path / "reasoning-run-history-workspace-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:reasoning-history-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'reasoning-history-foreign', 'Reasoning History Foreign',
                         'shared', 'workspace', ?, '2027-01-02T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:reasoning-history-foreign', ?, ?, 'owner',
                         'active', '2027-01-02T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50943))
    client.cookies.set("humanity_session", session_token)
    client.headers.update({
        "X-CSRF-Token": csrf_token,
        "X-Humanity-Workspace": foreign_workspace,
    })

    source = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Private foreign reasoning source",
        "content": "Private source content must not leak through run history.",
        "sources": [{
            "id": "reasoning-source",
            "uri": "https://example.org/private-reasoning-source",
        }],
        "evidence": [{
            "id": "reasoning-evidence",
            "source_id": "reasoning-source",
            "relation": "supports",
            "excerpt": "Private reasoning evidence excerpt.",
        }],
    })
    assert source.status_code == 201, source.text

    claim = client.post("/v1/claims", json={
        "knowledge_id": source.json()["id"],
        "statement": "Private foreign reasoning proposition",
        "evidence_ids": ["reasoning-evidence"],
    })
    assert claim.status_code == 201, claim.text

    created_run = client.post("/v1/reasoning/runs", json={
        "query": "Private foreign reasoning query marker",
        "root_claim_id": claim.json()["id"],
    })
    assert created_run.status_code == 201, created_run.text
    run = created_run.json()
    assert run["id"]

    # A known run from another workspace must be indistinguishable from an
    # unknown run ID in the currently selected workspace.
    client.headers["X-Humanity-Workspace"] = OWNER_WORKSPACE_ID
    foreign_history = client.get(f"/v1/reasoning/runs/{run['id']}")
    missing_history = client.get(
        "/v1/reasoning/runs/run:reasoning-history-not-present"
    )
    assert foreign_history.status_code == 404
    assert foreign_history.content == missing_history.content
    assert run["id"] not in foreign_history.text
    assert "Private foreign reasoning query marker" not in foreign_history.text
    assert "Private foreign reasoning proposition" not in foreign_history.text
    assert "Private source content" not in foreign_history.text

    # The selected workspace can still retrieve its own immutable run.
    client.headers["X-Humanity-Workspace"] = foreign_workspace
    own_history = client.get(f"/v1/reasoning/runs/{run['id']}")
    assert own_history.status_code == 200, own_history.text
    assert own_history.json()["id"] == run["id"]
    assert own_history.json()["query"] == "Private foreign reasoning query marker"
