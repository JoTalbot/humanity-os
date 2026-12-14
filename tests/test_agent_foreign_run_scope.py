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
