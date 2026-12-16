from __future__ import annotations

import sqlite3

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_memory_event_listing_rejects_cross_workspace_parent_edges(tmp_path):
    """Read filters must defend against legacy rows that bypassed write triggers."""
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

    # Simulate rows left by an older or externally modified database. The
    # production triggers normally reject these cross-workspace relationships.
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER validate_memory_events_proposal_id_insert_workspace")
        connection.execute("DROP TRIGGER validate_memory_events_memory_id_insert_workspace")
        connection.executemany(
            """INSERT INTO memory_events(
                   id, proposal_id, memory_id, event_type, actor, occurred_at,
                   details, workspace_id
               ) VALUES (?, ?, ?, ?, 'test', ?, '{}', ?)""",
            [
                (
                    "event:foreign-proposal-parent",
                    local_proposal["id"],
                    None,
                    "legacy_cross_workspace_proposal",
                    "2026-12-16T00:01:00+00:00",
                    foreign_workspace,
                ),
                (
                    "event:foreign-memory-child",
                    local_proposal["id"],
                    foreign_memory["id"],
                    "legacy_cross_workspace_memory",
                    "2026-12-16T00:02:00+00:00",
                    OWNER_WORKSPACE_ID,
                ),
            ],
        )

    # Each query would match the event's own workspace and requested ID.
    # It must still reject the row when any populated parent belongs elsewhere.
    by_foreign_workspace_local_proposal = memory.list_events(
        proposal_id=local_proposal["id"], workspace_id=foreign_workspace
    )
    by_local_workspace_foreign_memory = memory.list_events(
        memory_id=foreign_memory["id"], workspace_id=OWNER_WORKSPACE_ID
    )
    valid_foreign_events = memory.list_events(
        proposal_id=foreign_proposal["id"], workspace_id=foreign_workspace
    )

    assert by_foreign_workspace_local_proposal == []
    assert by_local_workspace_foreign_memory == []
    assert {event["event_type"] for event in valid_foreign_events} == {
        "proposal_created",
        "proposal_approved",
    }
