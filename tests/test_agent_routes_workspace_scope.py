import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_agent_run_and_event_routes_follow_the_selected_workspace(tmp_path):
    database = tmp_path / "agent-route-workspace-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    foreign_workspace = "workspace:agent-route-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'agent-route-foreign', 'Agent route foreign',
                         'shared', 'workspace', ?, '2026-12-15T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:agent-route-foreign', ?, ?, 'owner',
                         'active', '2026-12-15T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    foreign_run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    foreign_events = store.list_events(
        foreign_run_id,
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(foreign_events) == 1
    foreign_event_id = foreign_events[0]["id"]

    token, _csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50900))
    client.cookies.set("humanity_session", token)

    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}

    # Known run and event IDs must not cross the selected workspace.
    assert client.get("/v1/agents/runs", headers=owner_headers).json()["items"] == []
    assert client.get(
        "/v1/agents/events",
        params={"run_id": foreign_run_id},
        headers=owner_headers,
    ).json()["items"] == []

    # The same IDs remain available in the workspace to which the caller belongs.
    owner_runs = client.get("/v1/agents/runs", headers=foreign_headers)
    assert owner_runs.status_code == 200
    assert [run["id"] for run in owner_runs.json()["items"]] == [foreign_run_id]

    foreign_event_response = client.get(
        "/v1/agents/events",
        params={"run_id": foreign_run_id},
        headers=foreign_headers,
    )
    assert foreign_event_response.status_code == 200
    assert [event["id"] for event in foreign_event_response.json()["items"]] == [
        foreign_event_id
    ]

    unknown = client.get(
        "/v1/agents/runs",
        headers={"X-Humanity-Workspace": "workspace:agent-route-unknown"},
    )
    assert unknown.status_code == 403
