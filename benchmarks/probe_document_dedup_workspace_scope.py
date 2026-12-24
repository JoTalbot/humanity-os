"""Reproduce the document content-hash uniqueness scope trade-off.

Run with: python benchmarks/probe_document_dedup_workspace_scope.py
This is a SQLite schema micro-probe, not an application integration test.
"""
from __future__ import annotations

import sqlite3


CONTENT_HASH = "sha256:normalized-text-fixture"


def attempt_insert(connection: sqlite3.Connection, workspace_id: str) -> str:
    try:
        connection.execute(
            "INSERT INTO documents(workspace_id, content_hash) VALUES (?, ?)",
            (workspace_id, CONTENT_HASH),
        )
    except sqlite3.IntegrityError:
        return "duplicate"
    return "inserted"


def run_global_unique() -> tuple[str, str]:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """CREATE TABLE documents (
            workspace_id TEXT NOT NULL,
            content_hash TEXT NOT NULL UNIQUE
        )"""
    )
    return (
        attempt_insert(connection, "workspace:alpha"),
        attempt_insert(connection, "workspace:beta"),
    )


def run_workspace_unique() -> tuple[str, str, str]:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """CREATE TABLE documents (
            workspace_id TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            UNIQUE(workspace_id, content_hash)
        )"""
    )
    return (
        attempt_insert(connection, "workspace:alpha"),
        attempt_insert(connection, "workspace:alpha"),
        attempt_insert(connection, "workspace:beta"),
    )


def main() -> None:
    global_result = run_global_unique()
    scoped_result = run_workspace_unique()

    assert global_result == ("inserted", "duplicate")
    assert scoped_result == ("inserted", "duplicate", "inserted")

    print(f"global_unique: same-workspace then other-workspace = {global_result}")
    print(f"workspace_unique: same-workspace, repeat, other-workspace = {scoped_result}")
    print("PASS: global uniqueness couples workspace insertability; composite uniqueness scopes it.")


if __name__ == "__main__":
    main()
