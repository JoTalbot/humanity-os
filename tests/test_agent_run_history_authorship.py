import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from humanity_os.agent_runtime import AgentRuntimeStore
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




def test_agent_event_lookup_cannot_cross_workspace_run_boundary(tmp_path):
    database = tmp_path / "agent-event-workspace-boundary.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    foreign_workspace = "workspace:agent-events-foreign"
    foreign_principal = "principal:agent-events-foreign"
    _add_principal(database, foreign_principal)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'agent-events-foreign', 'Foreign events',
                         'shared', 'private', ?, '2026-12-16T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    foreign_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=foreign_workspace, principal_id=foreign_principal,
    )
    store.finish_run(
        foreign_run, result_digest="b" * 64, workspace_id=foreign_workspace,
    )

    # Knowing a foreign run ID does not let the owner workspace read its events.
    assert store.list_events(
        run_id=foreign_run, workspace_id=OWNER_WORKSPACE_ID,
    ) == []

    # The HTTP history endpoint must preserve the same parent-workspace
    # boundary when the caller supplies a known foreign run ID.
    owner_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50001))
    client.cookies.set("humanity_session", owner_token)
    response = client.get("/v1/agents/events", params={"run_id": foreign_run})
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert foreign_run not in str(response.json())

    # The database rejects a mismatched child workspace label before it
    # can corrupt the parent/child relationship.
    with (
        pytest.raises(sqlite3.IntegrityError, match="cross-workspace relationship denied"),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "UPDATE agent_events SET workspace_id = ? WHERE run_id = ?",
            (OWNER_WORKSPACE_ID, foreign_run),
        )
    assert store.list_events(
        run_id=foreign_run, workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert len(store.list_events(
        run_id=foreign_run, workspace_id=foreign_workspace,
    )) == 2
    assert store.list_events(
        run_id=foreign_run, workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert {
        event["event_type"] for event in store.list_events(
            run_id=foreign_run, workspace_id=foreign_workspace,
            principal_id=foreign_principal,
        )
    } == {"tool_invocation_started", "tool_invocation_completed"}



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

    # Omitted scope and explicit None are both unscoped. Neither may turn a
    # principal filter into a cross-workspace history query.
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



def test_agent_runtime_startup_recovery_is_scoped_to_owner_workspace(tmp_path):
    database = tmp_path / "agent-recovery-workspace-scope.sqlite3"
    create_app(str(database))
    foreign_workspace = "workspace:agent-recovery-foreign"
    now = datetime.now(UTC)
    expired_at = (now - timedelta(minutes=5)).isoformat()
    started_at = (now - timedelta(minutes=10)).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'agent-recovery-foreign', 'Foreign workspace',
                         'shared', 'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, started_at),
        )
        for run_id, workspace_id in (
            ("owner-expired-run", OWNER_WORKSPACE_ID),
            ("foreign-expired-run", foreign_workspace),
        ):
            connection.execute(
                """INSERT INTO agent_runs(
                       id, agent_id, tool_name, status, started_at, input_digest,
                       workspace_id, worker_id, lease_expires_at
                   ) VALUES (?, 'researcher', 'documents.search', 'running',
                             ?, ?, ?, 'stale-worker', ?)""",
                (run_id, started_at, "a" * 64, workspace_id, expired_at),
            )

    # Constructing another runtime simulates service startup. It may recover
    # owner-local legacy runs, but must not mutate an unrelated workspace.
    restarted = AgentRuntimeStore(database, worker_id="restarted-worker")
    with sqlite3.connect(database) as connection:
        statuses = dict(connection.execute(
            "SELECT id, status FROM agent_runs"
        ).fetchall())
    assert statuses == {
        "owner-expired-run": "failed",
        "foreign-expired-run": "running",
    }

    # The foreign workspace is recovered only when its scope is explicit.
    assert restarted.recover_expired_runs(
        now=now, workspace_id=foreign_workspace
    ) == 1
    with sqlite3.connect(database) as connection:
        foreign_status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = 'foreign-expired-run'"
        ).fetchone()[0]
    assert foreign_status == "failed"


def test_agent_run_recovery_requires_explicit_workspace_scope(tmp_path):
    database = tmp_path / "agent-recovery-explicit-scope.sqlite3"
    store = AgentRuntimeStore(database, worker_id="recovery-worker")
    now = datetime.now(UTC)
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        now=now - timedelta(minutes=10),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    # Omitted scope and explicit None must be side-effect-free.
    assert store.recover_expired_runs(now=now) == 0
    assert store.recover_expired_runs(
        now=now, workspace_id=None
    ) == 0
    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = ?", (run_id,)
        ).fetchone()[0]
    assert status == "running"

    # The same expired run is recovered once its workspace is explicit.
    assert store.recover_expired_runs(
        now=now, workspace_id=OWNER_WORKSPACE_ID
    ) == 1
    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = ?", (run_id,)
        ).fetchone()[0]
    assert status == "failed"


def test_agent_run_and_event_history_fail_closed_for_unknown_workspace(tmp_path):
    database = tmp_path / "agent-history-unknown-workspace.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:agent-history-unknown-scope"
    _add_principal(database, principal_id)
    store = app.state.agent_runtime.store
    now = datetime.now(UTC)
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        now=now - timedelta(minutes=10),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=principal_id,
    )

    unknown_workspace = "workspace:does-not-exist"
    assert store.list_runs(
        workspace_id=unknown_workspace, principal_id=principal_id
    ) == []
    assert store.list_events(
        workspace_id=unknown_workspace, principal_id=principal_id
    ) == []
    assert store.list_events(
        run_id=run_id, workspace_id=unknown_workspace,
        principal_id=principal_id,
    ) == []

    # An unknown workspace selection must not recover or otherwise mutate a
    # known run in the owner's workspace as a side effect of a history read.
    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = ?", (run_id,)
        ).fetchone()[0]
    assert status == "running"

    # The same expired run is recoverable only with its actual, explicitly
    # selected workspace. Call recovery directly so list_runs' intentional
    # opportunistic recovery does not consume the expected transition first.
    assert store.recover_expired_runs(
        now=now, workspace_id=OWNER_WORKSPACE_ID
    ) == 1
    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = ?", (run_id,)
        ).fetchone()[0]
    assert status == "failed"
