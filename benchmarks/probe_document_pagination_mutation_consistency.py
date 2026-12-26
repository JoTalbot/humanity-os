"""Deterministic SQLite probe for keyset pagination under live mutations.

This models the ordering and workspace/visibility predicates of Documents
pagination. It is not an application endpoint or snapshot-isolation benchmark.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections.abc import Sequence
from typing import Any

BASE_ROWS = (
    ("doc-06", "2026-01-01T00:00:00Z"),
    ("doc-05", "2026-01-01T00:00:00Z"),
    ("doc-04", "2026-01-01T00:00:00Z"),
    ("doc-03", "2026-01-01T00:00:00Z"),
    ("doc-02", "2026-01-01T00:00:00Z"),
    ("doc-01", "2026-01-01T00:00:00Z"),
)


def open_fixture(rows: Sequence[tuple[str, str]] = BASE_ROWS) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        """CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            visible INTEGER NOT NULL
        )"""
    )
    connection.executemany(
        "INSERT INTO documents VALUES (?, 'workspace-a', ?, 1)", rows
    )
    connection.execute(
        "CREATE INDEX idx_documents_workspace_created_id "
        "ON documents(workspace_id, created_at DESC, id DESC)"
    )
    return connection


def fetch_page(
    connection: sqlite3.Connection,
    limit: int,
    cursor: tuple[str, str] | None = None,
    *,
    offset: int | None = None,
) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, created_at FROM documents "
        "WHERE workspace_id = ? AND visible = 1"
    )
    params: list[object] = ["workspace-a"]
    if cursor is not None:
        sql += " AND (created_at < ? OR (created_at = ? AND id < ?))"
        params.extend((cursor[0], cursor[0], cursor[1]))
    sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
    params.append(limit)
    if offset is not None:
        sql += " OFFSET ?"
        params.append(offset)
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def ids(rows: Sequence[dict[str, Any]]) -> list[str]:
    return [row["id"] for row in rows]


def run_probe() -> dict[str, Any]:
    page_size = 2

    connection = open_fixture()
    first = fetch_page(connection, page_size)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute(
        "INSERT INTO documents VALUES "
        "('doc-07', 'workspace-a', '2026-01-01T00:00:00Z', 1)"
    )
    keyset_after_newest = ids(fetch_page(connection, page_size, cursor))
    offset_after_newest = ids(fetch_page(connection, page_size, offset=page_size))
    connection.close()

    connection = open_fixture()
    first = fetch_page(connection, page_size)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute("DELETE FROM documents WHERE id = 'doc-06'")
    keyset_after_delete = ids(fetch_page(connection, page_size, cursor))
    offset_after_delete = ids(fetch_page(connection, page_size, offset=page_size))
    connection.close()

    connection = open_fixture()
    first = fetch_page(connection, page_size)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute(
        "INSERT INTO documents VALUES "
        "('doc-04a', 'workspace-a', '2026-01-01T00:00:00Z', 1)"
    )
    keyset_after_backfill = ids(fetch_page(connection, page_size, cursor))
    connection.close()

    connection = open_fixture()
    first = fetch_page(connection, page_size)
    cursor = (first[-1]["created_at"], first[-1]["id"])
    connection.execute("UPDATE documents SET visible = 0 WHERE id = 'doc-04'")
    keyset_after_visibility_revocation = ids(fetch_page(connection, page_size, cursor))
    connection.close()

    return {
        "model": "workspace-scoped live keyset pagination",
        "page_size": page_size,
        "initial_page": ids(first),
        "scenarios": {
            "insert_newest": {
                "keyset_next": keyset_after_newest,
                "offset_next": offset_after_newest,
                "offset_duplicates": sorted(set(ids(first)) & set(offset_after_newest)),
            },
            "delete_before_cursor": {
                "keyset_next": keyset_after_delete,
                "offset_next": offset_after_delete,
                "keyset_keeps_unvisited": "doc-04" in keyset_after_delete,
                "offset_skips_unvisited": "doc-04" not in offset_after_delete,
            },
            "insert_below_cursor": {
                "keyset_next": keyset_after_backfill,
                "backfilled_row_visible": "doc-04a" in keyset_after_backfill,
            },
            "visibility_revocation": {
                "keyset_next": keyset_after_visibility_revocation,
                "revoked_row_excluded": "doc-04" not in keyset_after_visibility_revocation,
            },
        },
        "semantics": {
            "keyset": "stable continuation relative to the last observed sort key",
            "snapshot": "not provided; inserts/deletes/visibility changes can alter later pages",
            "authorization": "visibility is reevaluated on each page",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(run_probe(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
