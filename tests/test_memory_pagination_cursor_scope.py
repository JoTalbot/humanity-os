import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_memory_pagination_cursor_is_bound_to_workspace_and_principal(tmp_path):
    database = tmp_path / "scoped-memory-cursors.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store
    foreign_principal = "principal:cursor-foreign"
    foreign_workspace = "workspace:cursor-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Cursor Foreign', 'active', '2026-12-14T00:00:00+00:00')""",
            (foreign_principal,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'cursor-foreign', 'Cursor Foreign', 'shared', 'workspace', ?,
                         '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:cursor-foreign', ?, ?, 'owner', 'active',
                         '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, foreign_principal),
        )

    for index in range(2):
        store.create_proposal(
            title=f"Owner cursor item {index}",
            content=f"Owner workspace private memory {index}",
            rationale="Cursor scope regression.",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        store.create_proposal(
            title=f"Foreign cursor item {index}",
            content=f"Foreign workspace private memory {index}",
            rationale="Cursor scope regression.",
            workspace_id=foreign_workspace,
            actor_id=foreign_principal,
        )

    owner_page = store.list_proposals_page(
        limit=1, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert len(owner_page["items"]) == 1
    cursor = owner_page["next_cursor"]
    assert cursor

    # A cursor minted for one tenant/principal cannot be replayed in another
    # tenant or under another principal, even though the query remains scoped.
    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        store.list_proposals_page(
            limit=1,
            cursor=cursor,
            workspace_id=foreign_workspace,
            principal_id=foreign_principal,
        )
    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        store.list_proposals_page(
            limit=1,
            cursor=cursor,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id="principal:other-owner-context",
        )

    owner_next = store.list_proposals_page(
        limit=1,
        cursor=cursor,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(owner_next["items"]) == 1
    assert owner_next["next_cursor"] is None
    assert all(item["workspace_id"] == OWNER_WORKSPACE_ID for item in owner_page["items"] + owner_next["items"])
