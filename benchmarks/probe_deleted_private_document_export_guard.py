"""Execute the current workspace-export privacy predicate against a delete fixture.

Run with: python benchmarks/probe_deleted_private_document_export_guard.py
This remains a SQLite contract probe, not a DocumentStore integration test.
"""
from __future__ import annotations

import sqlite3

WORKSPACE = "workspace:shared"
REQUESTER = "principal:member-a"
FOREIGN_AUTHOR = "principal:member-b"

# Kept structurally aligned with KnowledgeStore.export_workspace(). This is the
# complete authorship predicate, including its system-event exceptions.
EXPORT_GUARD_SQL = """SELECT 1
FROM resource_authorship AS resource
WHERE resource.workspace_id = ?
  AND (
    (
      resource.visibility = 'personal_private'
      AND NOT (
        (resource.actor_kind = 'human' AND resource.actor_id = ?)
        OR (
          resource.actor_kind = 'system'
          AND resource.resource_type = 'knowledge_revisions'
          AND EXISTS (
            SELECT 1 FROM knowledge_revisions AS revision
            JOIN resource_authorship AS parent
              ON parent.resource_type = 'knowledge'
             AND parent.resource_id = revision.record_id
             AND parent.workspace_id = resource.workspace_id
            WHERE resource.resource_id =
                  revision.record_id || ':' || CAST(revision.revision AS TEXT)
              AND parent.actor_kind = 'human'
              AND parent.actor_id = ?
              AND parent.visibility = 'personal_private'
          )
        )
        OR (
          resource.actor_kind = 'system'
          AND resource.resource_type = 'agent_events'
          AND EXISTS (
            SELECT 1 FROM agent_events AS event
            JOIN agent_runs AS run
              ON run.id = event.run_id
             AND run.workspace_id = event.workspace_id
            JOIN resource_authorship AS parent
              ON parent.resource_type = 'agent_runs'
             AND parent.resource_id = run.id
             AND parent.workspace_id = run.workspace_id
            WHERE event.id = resource.resource_id
              AND event.workspace_id = resource.workspace_id
              AND parent.actor_kind = 'human'
              AND parent.actor_id = ?
              AND parent.visibility = 'personal_private'
          )
        )
        OR (
          resource.actor_kind = 'system'
          AND resource.resource_type = 'memory_events'
          AND EXISTS (
            SELECT 1 FROM memory_events AS event
            JOIN resource_authorship AS parent
              ON parent.workspace_id = event.workspace_id
             AND parent.actor_kind = 'human'
             AND parent.actor_id = ?
             AND parent.visibility = 'personal_private'
             AND (
               (parent.resource_type = 'memory_items'
                AND parent.resource_id = event.memory_id)
               OR
               (parent.resource_type = 'memory_proposals'
                AND parent.resource_id = event.proposal_id)
             )
            WHERE event.id = resource.resource_id
              AND event.workspace_id = resource.workspace_id
          )
        )
      )
    )
    OR (
      resource.actor_kind = 'system'
      AND resource.visibility != 'personal_private'
      AND resource.resource_type NOT IN (
        'knowledge_revisions', 'memory_events', 'agent_events'
      )
    )
  )
LIMIT 1"""


def build_fixture() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(
        """
        CREATE TABLE documents (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL);
        CREATE TABLE document_chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE
        );
        CREATE TABLE document_sources (
            document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE
        );
        -- Polymorphic registry deliberately has no FK to domain resource tables.
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL, actor_kind TEXT NOT NULL,
            actor_id TEXT, visibility TEXT NOT NULL,
            PRIMARY KEY (resource_type, resource_id)
        );
        CREATE TABLE knowledge_revisions (record_id TEXT, revision INTEGER);
        CREATE TABLE agent_events (id TEXT, run_id TEXT, workspace_id TEXT);
        CREATE TABLE agent_runs (id TEXT, workspace_id TEXT);
        CREATE TABLE memory_events (
            id TEXT, workspace_id TEXT, memory_id TEXT, proposal_id TEXT
        );
        """
    )
    return connection


def export_guard_denies(
    connection: sqlite3.Connection,
    workspace_id: str = WORKSPACE,
    principal_id: str = REQUESTER,
) -> bool:
    params = (workspace_id, principal_id, principal_id, principal_id, principal_id)
    return connection.execute(EXPORT_GUARD_SQL, params).fetchone() is not None


def count(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0])


def add_private_document(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT INTO documents VALUES ('document:deleted', ?)", (WORKSPACE,))
    connection.execute(
        "INSERT INTO document_chunks VALUES ('chunk:deleted', 'document:deleted')"
    )
    connection.execute("INSERT INTO document_sources VALUES ('document:deleted')")
    connection.executemany(
        "INSERT INTO resource_authorship VALUES (?, ?, ?, 'human', ?, 'personal_private')",
        [
            ("documents", "document:deleted", WORKSPACE, FOREIGN_AUTHOR),
            ("document_chunks", "chunk:deleted", WORKSPACE, FOREIGN_AUTHOR),
            ("document_sources", "document:deleted", WORKSPACE, FOREIGN_AUTHOR),
        ],
    )


def main() -> None:
    connection = build_fixture()
    add_private_document(connection)
    assert export_guard_denies(connection), "live foreign-private document must deny export"

    connection.execute("BEGIN IMMEDIATE")
    connection.execute("DELETE FROM documents WHERE id = ?", ("document:deleted",))
    connection.commit()

    payload_counts = {
        table: count(connection, table)
        for table in ("documents", "document_chunks", "document_sources")
    }
    orphan_count = count(connection, "resource_authorship")
    assert payload_counts == {"documents": 0, "document_chunks": 0, "document_sources": 0}
    assert orphan_count == 3
    assert export_guard_denies(connection), (
        "the complete export predicate still denies on orphan private document metadata"
    )

    # A live foreign-private resource must continue to deny after candidate cleanup.
    connection.execute(
        """DELETE FROM resource_authorship
           WHERE workspace_id = ?
             AND resource_type IN ('documents', 'document_chunks', 'document_sources')""",
        (WORKSPACE,),
    )
    assert not export_guard_denies(connection), "deleted-only metadata should no longer deny"
    connection.execute(
        """INSERT INTO resource_authorship VALUES
           ('knowledge', 'live-private', ?, 'human', ?, 'personal_private')""",
        (WORKSPACE, FOREIGN_AUTHOR),
    )
    assert export_guard_denies(connection), "live foreign-private resource must still deny"

    # Scope isolation: an orphan in a different workspace cannot affect this export.
    connection.execute("DELETE FROM resource_authorship")
    connection.execute(
        """INSERT INTO resource_authorship VALUES
           ('documents', 'other-workspace-orphan', 'workspace:other',
            'human', ?, 'personal_private')""",
        (FOREIGN_AUTHOR,),
    )
    assert not export_guard_denies(connection)

    print(f"payload_rows_after_delete: {payload_counts}")
    print(f"orphan_authorship_rows_after_delete: {orphan_count}")
    print("complete_export_predicate_after_delete: DENY")
    print("deleted-only metadata after candidate cleanup: ALLOW")
    print("live foreign-private resource after candidate cleanup: DENY")
    print("other-workspace orphan: does not affect selected workspace")
    print("PASS: full export predicate reproduces stale document-authorship gating.")


if __name__ == "__main__":
    main()
