import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_non_owner_agent_invocation_is_denied_before_tool_dispatch_or_run_creation(
    tmp_path, monkeypatch
):
    database = tmp_path / "denied-agent-invocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:denied-agent-invoker"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-15T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active',
                         '2026-12-15T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )

    session_token, csrf_token = app.state.auth_store.create_session(principal_id)
    client = TestClient(app, client=("127.0.0.1", 50003))
    client.cookies.set("humanity_session", session_token)
    client.headers.update(
        {
            "X-CSRF-Token": csrf_token,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        }
    )

    dispatch_attempts = []

    def unexpected_dispatch(*args, **kwargs):
        dispatch_attempts.append((args, kwargs))
        raise AssertionError("denied request reached AgentRuntime.invoke")

    monkeypatch.setattr(app.state.agent_runtime, "invoke", unexpected_dispatch)

    def resource_counts():
        with sqlite3.connect(database) as connection:
            return {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("agent_runs", "agent_events")
            }

    before = resource_counts()
    response = client.post(
        "/v1/agents/researcher/invoke",
        json={"tool_name": "documents.search", "arguments": {"query": "private"}},
    )
    after = resource_counts()

    assert response.status_code == 403, response.text
    assert dispatch_attempts == []
    assert after == before
