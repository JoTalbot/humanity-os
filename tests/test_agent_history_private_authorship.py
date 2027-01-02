"""Agent Runtime history privacy and explicit workspace sharing regressions."""

import sqlite3
from datetime import UTC, datetime

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_agent_history_keeps_private_records_author_scoped(tmp_path):
    """Workspace owners cannot inspect another member's personal agent history."""
    database = tmp_path / "agent-history-private-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    member_id = "principal:agent-history-private-member"
    created_at = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private History Member', 'active', ?)""",
            (member_id, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:agent-history-private-member",
                OWNER_WORKSPACE_ID,
                member_id,
                created_at,
            ),
        )

    owner_private_run = store.start_run(
        "researcher",
        "knowledge.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    member_private_run = store.start_run(
        "researcher",
        "knowledge.search",
        "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=member_id,
    )
    owner_shared_run = store.start_run(
        "curator",
        "knowledge.search",
        "c" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    # Sharing is explicit. Default personal history remains private.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'agent_runs' AND resource_id = ?""",
            (owner_shared_run,),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'agent_events' AND resource_id IN (
                   SELECT id FROM agent_events WHERE run_id = ?
               )""",
            (owner_shared_run,),
        )

    owner_runs = {
        item["id"]
        for item in store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    }
    member_runs = {
        item["id"]
        for item in store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=member_id,
        )
    }
    assert owner_runs == {owner_private_run, owner_shared_run}
    assert member_runs == {member_private_run, owner_shared_run}

    owner_events = store.list_events(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    member_events = store.list_events(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=member_id,
    )
    assert {event["run_id"] for event in owner_events} == {
        owner_private_run,
        owner_shared_run,
    }
    assert {event["run_id"] for event in member_events} == {
        member_private_run,
        owner_shared_run,
    }

    # Knowing a private run ID does not bypass authorship visibility.
    assert store.list_events(
        owner_private_run,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=member_id,
    ) == []
    assert store.list_events(
        member_private_run,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
