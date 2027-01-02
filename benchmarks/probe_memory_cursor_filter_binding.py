"""Reproduce MemoryStore keyset-cursor reuse across filters and collections.

This is an isolated research probe. It creates a disposable database and does
not touch application data or change production behavior.
"""
from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from humanity_os.app import create_app


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="humanity-memory-cursor-") as directory:
        database = Path(directory) / "probe.sqlite3"
        app = create_app(str(database), allow_unauthenticated_local=True)
        store = app.state.memory_store
        now = datetime.now(UTC)

        records = {}
        for key in ("approved_new", "pending_anchor", "pending_old", "approved_old"):
            records[key] = store.create_proposal(
                title=f"Cursor probe {key}",
                content=f"Disposable content for {key}.",
                rationale="Research-only cursor scope probe.",
            )

        # Give proposals deterministic, distinct keyset positions. The
        # timestamps are deliberately before the approval-generated memories.
        positions = {
            "approved_new": now - timedelta(days=1),
            "pending_anchor": now - timedelta(days=2),
            "pending_old": now - timedelta(days=3),
            "approved_old": now - timedelta(days=4),
        }
        with store._connect() as connection:
            for key, proposal in records.items():
                connection.execute(
                    "UPDATE memory_proposals SET created_at = ? WHERE id = ?",
                    (positions[key].isoformat(), proposal["id"]),
                )

        approved_ids = {
            store.approve(records[key]["id"])["id"]
            for key in ("approved_new", "approved_old")
        }

        pending_page = store.list_proposals_page(status="pending_review", limit=1)
        cursor = pending_page["next_cursor"]
        if cursor is None:
            raise RuntimeError("Probe setup failed to produce a pending cursor")

        fresh_approved = store.list_proposals_page(status="approved", limit=10)
        replayed_approved = store.list_proposals_page(
            status="approved", limit=10, cursor=cursor
        )
        fresh_approved_ids = {item["id"] for item in fresh_approved["items"]}
        replayed_approved_ids = {item["id"] for item in replayed_approved["items"]}
        skipped_approved_ids = sorted(fresh_approved_ids - replayed_approved_ids)

        fresh_memories = store.list_memories_page(status="active", limit=10)
        cross_collection = store.list_memories_page(
            status="active", limit=10, cursor=cursor
        )
        fresh_memory_ids = {item["id"] for item in fresh_memories["items"]}
        cross_collection_ids = {item["id"] for item in cross_collection["items"]}
        skipped_memory_ids = sorted(fresh_memory_ids - cross_collection_ids)

        # Check the reverse direction too. Memory rows use updated_at while
        # proposals use created_at, so this replay may be accepted without
        # omitting rows; acceptance itself proves collection scope is unchecked.
        memory_page = store.list_memories_page(status="active", limit=1)
        memory_cursor = memory_page["next_cursor"]
        if memory_cursor is None:
            raise RuntimeError("Probe setup failed to produce a memory cursor")
        reverse_cross_collection = store.list_proposals_page(
            status="approved", limit=10, cursor=memory_cursor
        )
        reverse_collection_cursor_accepted = True

        result = {
            "pending_page_count": len(pending_page["items"]),
            "fresh_approved_count": len(fresh_approved_ids),
            "approved_with_pending_cursor_count": len(replayed_approved_ids),
            "approved_rows_skipped_by_filter_reuse": len(skipped_approved_ids),
            "fresh_active_memory_count": len(fresh_memory_ids),
            "active_memories_with_proposal_cursor_count": len(cross_collection_ids),
            "active_memory_rows_skipped_by_collection_reuse": len(skipped_memory_ids),
            "reverse_collection_cursor_accepted": reverse_collection_cursor_accepted,
            "reverse_collection_result_count": len(reverse_cross_collection["items"]),
            "approved_ids_created": len(approved_ids),
            "interpretation": (
                "cursor reuse changes the keyset boundary without rejecting a "
                "different filter or collection"
            ),
        }
        print(json.dumps(result, indent=2, sort_keys=True))

        # Exit successfully only when the probe demonstrates both mismatches.
        if (
            not skipped_approved_ids
            or not skipped_memory_ids
            or not reverse_collection_cursor_accepted
        ):
            raise RuntimeError("Expected cursor-scope mismatch was not reproduced")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
