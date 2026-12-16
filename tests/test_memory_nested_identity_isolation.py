from __future__ import annotations

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_memory_event_cannot_join_parent_and_child_from_different_workspaces(tmp_path):
    """Event scope must agree with every referenced proposal and memory parent."""
    database = tmp_path / "memory-nested-isolation.sqlite3"
    app = create_app(str(database))
    memory = app.state.memory_store
    foreign_workspace = "workspace:foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign', 'Foreign', 'personal', 'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-16T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:owner:foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                "2026-12-16T00:00:00+00:00",
            ),
        )

    local_proposal = memory.create_proposal(
        title="Local proposal",
        content="A local workspace memory proposal.",
        rationale="Local source context.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_proposal = memory.create_proposal(
        title="Foreign proposal",
        content="A separate foreign workspace memory proposal.",
        rationale="Foreign source context.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_memory = memory.approve(
        foreign_proposal["id"], workspace_id=foreign_workspace
    )

    # The individual foreign keys are valid, but this event illegally combines
    # a local proposal parent with a foreign memory child in the foreign scope.
    # The schema trigger must reject the invalid cross-workspace parent edge.
    with sqlite3.connect(database) as connection, pytest.raises(
        sqlite3.IntegrityError, match="cross-workspace relationship denied"
    ):
            connection.execute(
                """INSERT INTO memory_events(
                       id, proposal_id, memory_id, event_type, actor, occurred_at,
                       details, workspace_id
                   ) VALUES (?, ?, ?, 'cross_parent_probe', 'test', ?, '{}', ?)""",
                (
                    "event:cross-workspace-parent-child",
                    local_proposal["id"],
                    foreign_memory["id"],
                    "2026-12-16T00:01:00+00:00",
                    foreign_workspace,
                ),
            )

    by_local_parent = memory.list_events(
        proposal_id=local_proposal["id"], workspace_id=foreign_workspace
    )
    by_foreign_child = memory.list_events(
        memory_id=foreign_memory["id"], workspace_id=foreign_workspace
    )
    valid_foreign_events = memory.list_events(
        proposal_id=foreign_proposal["id"], workspace_id=foreign_workspace
    )

    assert by_local_parent == []
    assert by_foreign_child == []
    assert {event["event_type"] for event in valid_foreign_events} == {
        "proposal_created",
        "proposal_approved",
    }
