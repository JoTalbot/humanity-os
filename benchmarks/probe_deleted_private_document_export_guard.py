"""Reproduce stale document authorship rows after cascading document deletion.

Run with: python benchmarks/probe_deleted_private_document_export_guard.py
This is a schema/query micro-probe, not a DocumentStore integration test.
"""
from __future__ import annotations

import sqlite3


WORKSPACE = "workspace:shared"
REQUESTER = "principal:member-a"
AUTHOR = "principal:member-b"
DOCUMENT = "document:deleted"
CHUNK = "chunk:deleted"


def build_fixture() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL
        );
        CREATE TABLE document_chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE
        );
        CREATE TABLE document_sources (
            document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE
        );
        -- Mirrors the current registry: resource IDs are polymorphic, not FK-backed.
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            actor_kind TEXT NOT NULL,
            actor_id TEXT,
            visibility TEXT NOT NULL,
            PRIMARY KEY (resource_type, resource_id)
        );
        INSERT INTO documents VALUES ('document:deleted', 'workspace:shared');
        INSERT INTO document_chunks VALUES ('chunk:deleted', 'document:deleted');
        INSERT INTO document_sources VALUES ('document:deleted');
        INSERT INTO resource_authorship VALUES
            ('documents', 'document:deleted', 'workspace:shared',
             'human', 'principal:member-b', 'personal_private'),
            ('document_chunks', 'chunk:deleted', 'workspace:shared',
             'human', 'principal:member-b', 'personal_private'),
            ('document_sources', 'document:deleted', 'workspace:shared',
             'human', 'principal:member-b', 'personal_private');
        """
    )
    return connection


def export_guard_denies(connection: sqlite3.Connection) -> bool:
    # The document-related slice of KnowledgeStore.export_workspace's
    # foreign-private predicate; it intentionally mirrors its no-live-row join.
    return connection.execute(
        """SELECT 1 FROM resource_authorship AS resource
           WHERE resource.workspace_id = ?
             AND resource.visibility = 'personal_private'
             AND NOT (
                 resource.actor_kind = 'human' AND resource.actor_id = ?
             )
           LIMIT 1""",
        (WORKSPACE, REQUESTER),
    ).fetchone() is not None


def count(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0])


def main() -> None:
    connection = build_fixture()
    assert export_guard_denies(connection), "foreign private source should block export before deletion"

    connection.execute("BEGIN IMMEDIATE")
    connection.execute("DELETE FROM documents WHERE id = ?", (DOCUMENT,))
    connection.commit()

    live_counts = {
        table: count(connection, table)
        for table in ("documents", "document_chunks", "document_sources")
    }
    orphan_authorship = count(connection, "resource_authorship")
    assert live_counts == {"documents": 0, "document_chunks": 0, "document_sources": 0}
    assert orphan_authorship == 3
    assert export_guard_denies(connection), (
        "stale private authorship rows continue to block export after source deletion"
    )

    # Candidate cleanup semantics, not a production recommendation: only after
    # an explicit retention/audit policy decides these identity rows are disposable.
    connection.execute(
        """DELETE FROM resource_authorship
           WHERE workspace_id = ?
             AND resource_type IN ('documents', 'document_chunks', 'document_sources')
             AND resource_id IN (?, ?)""",
        (WORKSPACE, DOCUMENT, CHUNK),
    )
    assert not export_guard_denies(connection)

    print(f"live_document_tables_after_delete: {live_counts}")
    print(f"orphan_resource_authorship_rows: {orphan_authorship}")
    print("export_guard_after_delete: DENY (stale private resource metadata)")
    print("export_guard_after_explicit_registry_cleanup: ALLOW (fixture has no other private resources)")
    print("PASS: the fixture reproduces the stale-authorship export gate.")


if __name__ == "__main__":
    main()
