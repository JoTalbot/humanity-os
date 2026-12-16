import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_principal(database, principal_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-16T00:00:00+00:00')""",
            (principal_id, principal_id),
        )


def test_agent_run_history_is_private_to_initiating_principal(tmp_path):
    database = tmp_path / "private-agent-history.sqlite3"
    app = create_app(str(database))
    author_a = "principal:agent-history-a"
    author_b = "principal:agent-history-b"
    _add_principal(database, author_a)
    _add_principal(database, author_b)

    store = app.state.agent_runtime.store
    run_a = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author_a,
    )
    store.finish_run(run_a, result_digest="b" * 64, workspace_id=OWNER_WORKSPACE_ID)
    run_b = store.start_run(
        "researcher", "documents.search", "c" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author_b,
    )
    store.finish_run(run_b, result_digest="d" * 64, workspace_id=OWNER_WORKSPACE_ID)

    assert [row["id"] for row in store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author_a
    )] == [run_a]
    assert [row["id"] for row in store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author_b
    )] == [run_b]
    assert store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []

    events_a = store.list_events(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author_a
    )
    assert {row["run_id"] for row in events_a} == {run_a}
    assert {row["event_type"] for row in events_a} == {
        "tool_invocation_started", "tool_invocation_completed"
    }
    assert store.list_events(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []

    # Legacy/system-created runs have no human initiator and are not exposed
    # through a principal-scoped history query.
    system_run = store.start_run(
        "researcher", "documents.search", "e" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
    )
    store.finish_run(system_run, result_digest="f" * 64, workspace_id=OWNER_WORKSPACE_ID)
    assert system_run not in {
        row["id"] for row in store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=author_a
        )
    }

    # The owner-facing API must apply the same author filter. Workspace
    # ownership alone does not grant access to another principal's private run.
    client = TestClient(app, client=("127.0.0.1", 50000))
    owner_session, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", owner_session)
    assert client.get("/v1/agents/runs").json()["items"] == []
    assert client.get("/v1/agents/events").json()["items"] == []


def test_principal_scoped_agent_history_requires_explicit_workspace(tmp_path):
    database = tmp_path / "agent-history-scope.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:agent-history-scope"
    _add_principal(database, principal_id)
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=principal_id,
    )
    store.finish_run(run_id, result_digest="b" * 64, workspace_id=OWNER_WORKSPACE_ID)

    # An omitted scope and an explicit None are both unscoped. Neither may
    # turn a principal filter into a cross-workspace history query.
    assert store.list_runs(principal_id=principal_id) == []
    assert store.list_runs(workspace_id=None, principal_id=principal_id) == []
    assert store.list_events(principal_id=principal_id) == []
    assert store.list_events(workspace_id=None, principal_id=principal_id) == []

    # Supplying the selected workspace retains the author's own history.
    assert [row["id"] for row in store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=principal_id
    )] == [run_id]
    assert {row["run_id"] for row in store.list_events(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=principal_id
    )} == {run_id}
