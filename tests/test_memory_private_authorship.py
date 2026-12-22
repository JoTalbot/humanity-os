import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_memory_author(database, principal_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-15T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )


def _create_private_proposal(memory_store, author_id, suffix):
    return memory_store.create_proposal(
        title=f"Private proposal {suffix}",
        content=f"Unique private memory content {suffix}",
        rationale=f"Private rationale {suffix}",
        actor="editor",
        actor_id=author_id,
        actor_kind="human",
        principal_id=author_id,
        workspace_id=OWNER_WORKSPACE_ID,
    )


def test_memory_private_authorship_filters_proposals_memories_and_events(tmp_path):
    database = tmp_path / "memory-private-authorship.sqlite3"
    app = create_app(str(database))
    author_id = "principal:memory-private-author"
    _add_memory_author(database, author_id)
    store = app.state.memory_store

    proposal = _create_private_proposal(store, author_id, "primary")
    proposal_id = proposal["id"]

    # Workspace ownership does not grant access to another member's private proposal.
    assert store.get_proposal(
        proposal_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    owner_page = store.list_proposals_page(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert proposal_id not in {item["id"] for item in owner_page["items"]}
    assert owner_page["pending_count"] == 0
    assert store.list_events(
        proposal_id=proposal_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    with pytest.raises(LookupError):
        store.approve(
            proposal_id,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(LookupError):
        store.reject(
            proposal_id,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    # The author can review the proposal and create its private durable memory.
    assert store.get_proposal(
        proposal_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) is not None
    memory = store.approve(
        proposal_id,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
        principal_id=author_id,
    )
    memory_id = memory["id"]
    assert store.get_memory(
        memory_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) is not None
    assert store.get_memory(
        memory_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert memory_id not in {
        item["id"] for item in store.list_memories(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    }
    assert store.set_archived(
        memory_id,
        True,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.list_events(
        proposal_id=proposal_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    assert store.list_events(
        proposal_id=proposal_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
