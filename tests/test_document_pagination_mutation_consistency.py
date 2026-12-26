"""Regression tests for live mutation semantics of keyset pagination."""
from __future__ import annotations

from benchmarks.probe_document_pagination_mutation_consistency import (
    fetch_page,
    open_fixture,
)


def test_newest_insert_does_not_duplicate_keyset_but_offset_does() -> None:
    connection = open_fixture()
    first = fetch_page(connection, 2)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute(
        "INSERT INTO documents VALUES "
        "('doc-07', 'workspace-a', '2026-01-01T00:00:00Z', 1)"
    )

    keyset = fetch_page(connection, 2, cursor)
    offset = fetch_page(connection, 2, offset=2)

    assert [row["id"] for row in keyset] == ["doc-04", "doc-03"]
    assert [row["id"] for row in offset] == ["doc-05", "doc-04"]
    assert {row["id"] for row in first}.isdisjoint(row["id"] for row in keyset)
    connection.close()


def test_delete_before_cursor_does_not_shift_keyset_but_offset_skips() -> None:
    connection = open_fixture()
    first = fetch_page(connection, 2)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute("DELETE FROM documents WHERE id = 'doc-06'")

    keyset = fetch_page(connection, 2, cursor)
    offset = fetch_page(connection, 2, offset=2)

    assert [row["id"] for row in keyset] == ["doc-04", "doc-03"]
    assert [row["id"] for row in offset] == ["doc-03", "doc-02"]
    assert "doc-04" not in [row["id"] for row in offset]
    connection.close()


def test_backfilled_row_below_cursor_can_appear_on_later_page() -> None:
    connection = open_fixture()
    first = fetch_page(connection, 2)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute(
        "INSERT INTO documents VALUES "
        "('doc-04a', 'workspace-a', '2026-01-01T00:00:00Z', 1)"
    )

    later = fetch_page(connection, 2, cursor)

    assert [row["id"] for row in later] == ["doc-04a", "doc-04"]
    connection.close()


def test_visibility_is_rechecked_and_revoked_row_is_excluded() -> None:
    connection = open_fixture()
    first = fetch_page(connection, 2)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute("UPDATE documents SET visible = 0 WHERE id = 'doc-04'")

    later = fetch_page(connection, 2, cursor)

    assert [row["id"] for row in later] == ["doc-03", "doc-02"]
    assert "doc-04" not in [row["id"] for row in later]
    connection.close()


def test_tied_timestamps_use_unique_id_tiebreaker_without_gaps() -> None:
    connection = open_fixture()
    seen: list[str] = []
    cursor = None
    while True:
        page = fetch_page(connection, 2, cursor)
        if not page:
            break
        seen.extend(row["id"] for row in page)
        if len(page) < 2:
            break
        cursor = (page[-1]["created_at"], page[-1]["id"])

    assert seen == ["doc-06", "doc-05", "doc-04", "doc-03", "doc-02", "doc-01"]
    assert len(seen) == len(set(seen))
    connection.close()
