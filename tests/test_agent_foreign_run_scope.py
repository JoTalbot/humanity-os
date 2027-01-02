import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_foreign_agent_run_and_event_ids_cannot_be_read_or_finished_from_owner_scope(tmp_path):
    database = tmp_path / "foreign-agent-run.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    foreign_workspace = "workspace:foreign-agent-runs"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign-agent-runs', 'Foreign agent runs',
                         'shared', 'workspace', ?, '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:foreign-agent-runs', ?, ?, 'owner',
                         'active', '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    foreign_events = store.list_events(run_id, workspace_id=foreign_workspace)
    assert len(foreign_events) == 1
    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list_runs(workspace_id=None) == []
    assert store.list_runs(workspace_id="workspace:unknown") == []
    assert store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list_events(run_id, workspace_id=None) == []
    assert store.list_events(run_id, workspace_id="workspace:unknown") == []

    with pytest.raises(ValueError, match="missing or already finished"):
        store.finish_run(
            run_id,
            result_digest="b" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
        )

    still_running = store.list_runs(workspace_id=foreign_workspace)
    assert len(still_running) == 1
    assert still_running[0]["id"] == run_id
    assert still_running[0]["status"] == "running"
    assert store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID) == []
    assert len(store.list_events(run_id, workspace_id=foreign_workspace)) == 1

    store.finish_run(
        run_id,
        result_digest="c" * 64,
        workspace_id=foreign_workspace,
    )
    completed = store.list_runs(workspace_id=foreign_workspace)
    assert completed[0]["status"] == "completed"
    assert len(store.list_events(run_id, workspace_id=foreign_workspace)) == 2


def test_private_agent_run_and_completion_events_remain_author_scoped(tmp_path):
    database = tmp_path / "private-agent-run-events.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    admin_principal = "principal:private-agent-admin"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Workspace Admin', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (admin_principal,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:private-agent-admin', ?, ?, 'admin', 'active',
                   '2026-12-15T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID, admin_principal),
        )

    run_id = store.start_run(
        "researcher",
        "documents.search",
        "d" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(
        run_id,
        result_digest="e" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
    )
    failed_run_id = store.start_run(
        "researcher",
        "documents.context",
        "f" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(
        failed_run_id,
        error_code="ProviderUnavailable",
        workspace_id=OWNER_WORKSPACE_ID,
    )

    owner_runs = store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert {run["id"] for run in owner_runs} == {run_id, failed_run_id}
    owner_events = store.list_events(
        run_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    failed_events = store.list_events(
        failed_run_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [event["event_type"] for event in owner_events] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
    assert [event["event_type"] for event in failed_events] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]

    # Workspace Admin does not gain access to another principal's private run
    # or its derived lifecycle events, whether the run completed or failed.
    assert store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=admin_principal
    ) == []
    assert store.list_events(
        run_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=admin_principal,
    ) == []
    assert store.list_events(
        failed_run_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=admin_principal,
    ) == []

    with sqlite3.connect(database) as connection:
        authorship = connection.execute(
            """SELECT resource_type, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type IN ('agent_runs', 'agent_events')
                 AND (resource_id IN (?, ?) OR resource_id IN (
                     SELECT id FROM agent_events WHERE run_id IN (?, ?)
                 ))
               ORDER BY resource_type, resource_id""",
            (run_id, failed_run_id, run_id, failed_run_id),
        ).fetchall()
    assert len(authorship) == 6
    assert all(
        actor_kind == "human"
        and actor_id == OWNER_PRINCIPAL_ID
        and visibility == "personal_private"
        for _, actor_kind, actor_id, visibility in authorship
    )
