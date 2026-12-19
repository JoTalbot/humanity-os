from __future__ import annotations

import sqlite3

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_private_agent_run_and_events_are_visible_only_to_initiating_principal(tmp_path):
    database = tmp_path / "private-agent-history.sqlite3"
    app = create_app(str(database))
    author_id = "principal:agent-history-author"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Agent history author', 'active', '2026-12-19T00:00:00Z')""",
            (author_id,),
        )

    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    store.finish_run(
        run_id,
        result_digest="b" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
    )

    author_runs = store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    owner_runs = store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:local-owner",
    )
    anonymous_runs = store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    )

    assert [run["id"] for run in author_runs] == [run_id]
    assert owner_runs == []
    assert anonymous_runs == []

    author_events = store.list_events(
        run_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    owner_events = store.list_events(
        run_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:local-owner",
    )
    anonymous_events = store.list_events(
        run_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    )

    assert [event["event_type"] for event in author_events] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
    assert owner_events == []
    assert anonymous_events == []
