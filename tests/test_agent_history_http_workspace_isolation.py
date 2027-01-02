"""HTTP-level cross-workspace isolation for agent run and event history."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_agent_history_endpoints_do_not_expose_foreign_workspace_run_ids(tmp_path):
    database = tmp_path / "agent-history-http-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:agent-history-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'agent-history-foreign', 'Agent History Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:agent-history-foreign', ?, ?, 'owner',
                         'active', '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    secret_tool_name = "foreign.workspace.secret.agent-tool"
    run_id = app.state.agent_runtime.store.start_run(
        "researcher",
        secret_tool_name,
        "a" * 64,
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50942))
    session_token, _csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    owner_runs = client.get(
        "/v1/agents/runs",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_runs.status_code == 200, owner_runs.text
    assert run_id not in str(owner_runs.json())
    assert secret_tool_name not in owner_runs.text

    owner_events = client.get(
        "/v1/agents/events",
        params={"run_id": run_id},
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_events.status_code == 200, owner_events.text
    assert owner_events.json() == {"items": []}
    assert run_id not in owner_events.text
    assert secret_tool_name not in owner_events.text

    # A caller who knows a foreign run ID must not be able to distinguish it
    # from an ID that does not exist in the selected workspace.
    missing_events = client.get(
        "/v1/agents/events",
        params={"run_id": "run:not-present-in-any-workspace"},
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert missing_events.status_code == owner_events.status_code
    assert missing_events.json() == owner_events.json()

    foreign_runs = client.get(
        "/v1/agents/runs",
        headers={"X-Humanity-Workspace": foreign_workspace},
    )
    assert foreign_runs.status_code == 200, foreign_runs.text
    assert [item["id"] for item in foreign_runs.json()["items"]] == [run_id]

    foreign_events = client.get(
        "/v1/agents/events",
        params={"run_id": run_id},
        headers={"X-Humanity-Workspace": foreign_workspace},
    )
    assert foreign_events.status_code == 200, foreign_events.text
    assert len(foreign_events.json()["items"]) == 1
    assert foreign_events.json()["items"][0]["run_id"] == run_id
    assert secret_tool_name in foreign_events.text
