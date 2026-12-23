from __future__ import annotations

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID


@pytest.mark.parametrize(
    "principal_id",
    [OWNER_PRINCIPAL_ID, "principal:unknown-memory-reader", None],
    ids=["owner", "unknown-principal", "anonymous"],
)
def test_memory_store_fails_closed_when_current_schema_authorship_registry_is_missing(
    tmp_path, principal_id
):
    database = tmp_path / "memory-missing-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store

    pending_approve = store.create_proposal(
        title="Pending approval",
        content="This proposal must remain pending without authorship metadata.",
        rationale="Missing-registry mutation regression.",
    )
    pending_reject = store.create_proposal(
        title="Pending rejection",
        content="This proposal must also remain unchanged.",
        rationale="Missing-registry mutation regression.",
    )
    approved = store.create_proposal(
        title="Existing memory",
        content="This memory must not be exposed or archived.",
        rationale="Missing-registry read regression.",
    )
    memory = store.approve(approved["id"])

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone()
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        event_count_before = connection.execute(
            "SELECT COUNT(*) FROM memory_events"
        ).fetchone()[0]
        connection.execute("DROP TABLE resource_authorship")

    assert store.get_proposal(
        pending_approve["id"], principal_id=principal_id
    ) is None
    assert store.get_memory(memory["id"], principal_id=principal_id) is None
    assert store.list_proposals_page(principal_id=principal_id) == {
        "items": [], "next_cursor": None, "pending_count": 0,
    }
    assert store.list_memories_page(principal_id=principal_id) == {
        "items": [], "next_cursor": None,
    }
    assert store.list_events(principal_id=principal_id) == []

    with pytest.raises(LookupError, match="Memory proposal was not found"):
        store.approve(
            pending_approve["id"], principal_id=principal_id
        )
    with pytest.raises(LookupError, match="Memory proposal was not found"):
        store.reject(
            pending_reject["id"], principal_id=principal_id
        )
    assert store.set_archived(
        memory["id"], True, principal_id=principal_id
    ) is None

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT status FROM memory_proposals WHERE id = ?",
            (pending_approve["id"],),
        ).fetchone()[0] == "pending_review"
        assert connection.execute(
            "SELECT status FROM memory_proposals WHERE id = ?",
            (pending_reject["id"],),
        ).fetchone()[0] == "pending_review"
        assert connection.execute(
            "SELECT status FROM memory_items WHERE id = ?", (memory["id"],)
        ).fetchone()[0] == "active"
        assert connection.execute(
            "SELECT COUNT(*) FROM memory_events"
        ).fetchone()[0] == event_count_before
