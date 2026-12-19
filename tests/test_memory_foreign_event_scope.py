import sqlite3

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_foreign_memory_parent_id_cannot_expose_known_event_ids_or_mutate_item(tmp_path):
    database = tmp_path / "foreign-memory-event-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store
    foreign_workspace = "workspace:foreign-memory-events"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign-memory-events', 'Foreign memory events',
                         'shared', 'workspace', ?, '2026-12-09T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:foreign-memory-events', ?, ?, 'owner',
                         'active', '2026-12-09T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    proposal = store.create_proposal(
        title="Foreign workspace memory",
        content="This memory and its event history belong to another workspace.",
        rationale="Exercise nested event scope enforcement.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    memory = store.approve(
        proposal["id"], workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    with sqlite3.connect(database) as connection:
        event_ids = [
            row[0] for row in connection.execute(
                "SELECT id FROM memory_events WHERE proposal_id = ? OR memory_id = ?",
                (proposal["id"], memory["id"]),
            )
        ]
    assert event_ids

    for scope in (OWNER_WORKSPACE_ID, None, "workspace:unknown"):
        assert store.get_proposal(
            proposal["id"], workspace_id=scope,
        ) is None
        assert store.get_memory(memory["id"], workspace_id=scope) is None
        assert store.list_events(
            proposal_id=proposal["id"], workspace_id=scope,
        ) == []
        assert store.list_events(
            memory_id=memory["id"], workspace_id=scope,
        ) == []
        assert store.set_archived(
            memory["id"], True, workspace_id=scope,
            actor_id=OWNER_PRINCIPAL_ID, principal_id=OWNER_PRINCIPAL_ID,
        ) is None

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT status FROM memory_items WHERE id = ? AND workspace_id = ?",
            (memory["id"], foreign_workspace),
        ).fetchone()[0] == "active"
        placeholders = ",".join("?" for _ in event_ids)
        assert connection.execute(
            f"SELECT COUNT(*) FROM memory_events WHERE id IN ({placeholders})",
            event_ids,
        ).fetchone()[0] == len(event_ids)

    assert store.get_proposal(
        proposal["id"], workspace_id=foreign_workspace,
    ) is not None
    assert store.get_memory(memory["id"], workspace_id=foreign_workspace) is not None
    assert store.list_events(
        proposal_id=proposal["id"], workspace_id=foreign_workspace,
    )
    assert store.list_events(
        memory_id=memory["id"], workspace_id=foreign_workspace,
    )
