from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.memory import MemoryStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.fixture
def memory_with_private_author(tmp_path):
    database = tmp_path / "private-memory.sqlite3"
    # Initialize all domain tables and the resource-authorship migrations.
    TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )

    author_id = "principal:private-author"
    admin_id = "principal:workspace-admin"
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """
            INSERT INTO principals(id, kind, display_name, status, created_at)
            VALUES (?, 'human', ?, 'active', ?)
            """,
            [
                (author_id, "Private author", now),
                (admin_id, "Workspace admin", now),
            ],
        )

    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Private proposal",
        content="Only its author should be able to read this.",
        rationale="Private authorship isolation regression test.",
        actor="member",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
        actor_kind="human",
        principal_id=author_id,
    )
    return store, proposal, author_id, admin_id


@pytest.mark.parametrize("reader_role", ["owner", "admin"])
def test_owner_and_admin_cannot_read_another_authors_private_proposal(
    memory_with_private_author, reader_role
):
    store, proposal, author_id, admin_id = memory_with_private_author
    reader_id = OWNER_PRINCIPAL_ID if reader_role == "owner" else admin_id

    assert store.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )["id"] == proposal["id"]
    assert store.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) is None
    assert store.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) == []
    page = store.list_proposals_page(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    )
    assert page == {"items": [], "next_cursor": None, "pending_count": 0}


@pytest.mark.parametrize("reader_role", ["owner", "admin"])
def test_owner_and_admin_cannot_read_another_authors_private_memory_or_events(
    memory_with_private_author, reader_role
):
    store, proposal, author_id, admin_id = memory_with_private_author
    memory = store.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
        principal_id=author_id,
    )
    reader_id = OWNER_PRINCIPAL_ID if reader_role == "owner" else admin_id

    assert store.get_memory(
        memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )["id"] == memory["id"]
    assert store.get_memory(
        memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) is None
    assert store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) == []
    assert store.list_events(
        proposal_id=proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=reader_id,
    ) == []
    assert len(
        store.list_events(
            proposal_id=proposal["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=author_id,
        )
    ) == 2
