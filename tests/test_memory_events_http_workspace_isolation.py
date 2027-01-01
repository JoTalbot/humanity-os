"""HTTP-level non-oracle checks for memory lifecycle history across workspaces."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_memory_event_history_does_not_disclose_foreign_workspace_identifiers(tmp_path):
    database = tmp_path / "memory-events-http-workspace-oracle.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:memory-events-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'memory-events-foreign', 'Memory Events Foreign',
                         'shared', 'workspace', ?, '2027-01-01T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:memory-events-foreign', ?, ?, 'owner',
                         'active', '2027-01-01T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    secret_marker = "FOREIGN-MEMORY-EVENT-HISTORY-MUST-NOT-LEAK"
    proposal = app.state.memory_store.create_proposal(
        title=secret_marker,
        content="Private lifecycle history in the second workspace.",
        rationale="Exercise the HTTP history oracle with a known foreign ID.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    memory = app.state.memory_store.approve(
        proposal["id"],
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50951))
    session_token, _csrf_token = app.state.auth_store.create_session(
        OWNER_PRINCIPAL_ID
    )
    client.cookies.set("humanity_session", session_token)

    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}
    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}

    # Positive controls: both history selectors work in their actual workspace.
    proposal_history = client.get(
        "/v1/memory/events",
        params={"proposal_id": proposal["id"]},
        headers=foreign_headers,
    )
    assert proposal_history.status_code == 200, proposal_history.text
    assert proposal_history.json()["items"]
    assert all(
        item["proposal_id"] == proposal["id"]
        for item in proposal_history.json()["items"]
    )

    memory_history = client.get(
        "/v1/memory/events",
        params={"memory_id": memory["id"]},
        headers=foreign_headers,
    )
    assert memory_history.status_code == 200, memory_history.text
    assert memory_history.json()["items"]
    assert all(
        item["memory_id"] == memory["id"]
        for item in memory_history.json()["items"]
    )

    # Negative controls: known foreign identifiers are indistinguishable from
    # identifiers that do not exist in the selected workspace.
    foreign_proposal_replay = client.get(
        "/v1/memory/events",
        params={"proposal_id": proposal["id"]},
        headers=owner_headers,
    )
    missing_proposal = client.get(
        "/v1/memory/events",
        params={"proposal_id": "proposal:not-present-in-any-workspace"},
        headers=owner_headers,
    )
    assert foreign_proposal_replay.status_code == missing_proposal.status_code == 200
    assert foreign_proposal_replay.json() == missing_proposal.json() == {"items": []}
    assert proposal["id"] not in foreign_proposal_replay.text
    assert secret_marker not in foreign_proposal_replay.text

    foreign_memory_replay = client.get(
        "/v1/memory/events",
        params={"memory_id": memory["id"]},
        headers=owner_headers,
    )
    missing_memory = client.get(
        "/v1/memory/events",
        params={"memory_id": "memory:not-present-in-any-workspace"},
        headers=owner_headers,
    )
    assert foreign_memory_replay.status_code == missing_memory.status_code == 200
    assert foreign_memory_replay.json() == missing_memory.json() == {"items": []}
    assert memory["id"] not in foreign_memory_replay.text
    assert secret_marker not in foreign_memory_replay.text

    unknown_workspace = client.get(
        "/v1/memory/events",
        params={"proposal_id": proposal["id"]},
        headers={"X-Humanity-Workspace": "workspace:memory-events-unknown"},
    )
    assert unknown_workspace.status_code == 403
    assert proposal["id"] not in unknown_workspace.text
    assert memory["id"] not in unknown_workspace.text
    assert secret_marker not in unknown_workspace.text
