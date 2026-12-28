from datetime import UTC, datetime, timedelta

from humanity_os.memory import MemoryStore


def _seed_memories(tmp_path):
    store = MemoryStore(tmp_path / "memory-pagination.sqlite3")
    base = datetime(2026, 12, 1, tzinfo=UTC)
    identifiers = {}
    for name in ("first", "middle", "last"):
        proposal = store.create_proposal(
            title=f"Pagination {name}",
            content=f"Disposable {name} memory.",
            rationale="Research-only pagination mutation fixture.",
        )
        identifiers[name] = store.approve(proposal["id"])["id"]

    with store._connect() as connection:
        for name, offset in (("first", 3), ("middle", 2), ("last", 1)):
            connection.execute(
                "UPDATE memory_items SET updated_at = ? WHERE id = ?",
                ((base + timedelta(seconds=offset)).isoformat(), identifiers[name]),
            )
    return store, identifiers, base


def test_memory_keyset_page_can_skip_unseen_item_moved_ahead(tmp_path):
    store, identifiers, base = _seed_memories(tmp_path)
    first_page = store.list_memories_page(status="active", limit=1)
    assert [item["id"] for item in first_page["items"]] == [identifiers["first"]]

    # A concurrent update moves an unseen row above the first-page boundary.
    with store._connect() as connection:
        connection.execute(
            "UPDATE memory_items SET updated_at = ? WHERE id = ?",
            ((base + timedelta(seconds=4)).isoformat(), identifiers["middle"]),
        )

    second_page = store.list_memories_page(
        status="active", limit=10, cursor=first_page["next_cursor"]
    )
    returned = {item["id"] for item in second_page["items"]}
    assert identifiers["middle"] not in returned
    assert identifiers["last"] in returned


def test_memory_keyset_page_can_repeat_seen_item_moved_behind(tmp_path):
    store, identifiers, base = _seed_memories(tmp_path)
    first_page = store.list_memories_page(status="active", limit=1)
    assert [item["id"] for item in first_page["items"]] == [identifiers["first"]]

    # A concurrent update moves an already-returned row below the page boundary.
    with store._connect() as connection:
        connection.execute(
            "UPDATE memory_items SET updated_at = ? WHERE id = ?",
            ((base - timedelta(seconds=1)).isoformat(), identifiers["first"]),
        )

    second_page = store.list_memories_page(
        status="active", limit=1, cursor=first_page["next_cursor"]
    )
    third_page = store.list_memories_page(
        status="active", limit=10, cursor=second_page["next_cursor"]
    )
    later_ids = {
        item["id"] for item in second_page["items"] + third_page["items"]
    }
    assert identifiers["first"] in later_ids


def test_memory_restore_during_traversal_can_hide_newly_active_row(tmp_path):
    store, identifiers, base = _seed_memories(tmp_path)
    # Keep the row's original ordering value while excluding it from the filter.
    with store._connect() as connection:
        connection.execute(
            "UPDATE memory_items SET status = 'archived' WHERE id = ?",
            (identifiers["last"],),
        )

    first_page = store.list_memories_page(status="active", limit=1)
    assert [item["id"] for item in first_page["items"]] == [identifiers["first"]]

    # The public restore operation changes both filter membership and updated_at.
    restored = store.set_archived(identifiers["last"], archived=False)
    assert restored is not None
    assert restored["status"] == "active"
    assert datetime.fromisoformat(restored["updated_at"]) > base

    second_page = store.list_memories_page(
        status="active", limit=10, cursor=first_page["next_cursor"]
    )
    returned = {item["id"] for item in second_page["items"]}
    assert identifiers["middle"] in returned
    assert identifiers["last"] not in returned
