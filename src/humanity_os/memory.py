"""Explicit owner-approved durable memory lifecycle."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
)


class MemoryStore:
    """Proposals never become memory without a separate approval operation."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS memory_proposals (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    source_document_id TEXT,
                    source_chunk_id TEXT,
                    status TEXT NOT NULL CHECK(status IN ('pending_review', 'approved', 'rejected')),
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT,
                    approved_memory_id TEXT,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS memory_items (
                    id TEXT PRIMARY KEY,
                    proposal_id TEXT NOT NULL UNIQUE REFERENCES memory_proposals(id),
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL UNIQUE,
                    rationale TEXT NOT NULL,
                    source_document_id TEXT,
                    source_chunk_id TEXT,
                    status TEXT NOT NULL CHECK(status IN ('active', 'archived')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS memory_events (
                    id TEXT PRIMARY KEY,
                    proposal_id TEXT REFERENCES memory_proposals(id),
                    memory_id TEXT REFERENCES memory_items(id),
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    details TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                    CHECK(proposal_id IS NOT NULL OR memory_id IS NOT NULL)
                )"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS memory_events_no_update
                   BEFORE UPDATE ON memory_events
                   BEGIN SELECT RAISE(ABORT, 'memory events are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS memory_events_no_delete
                   BEFORE DELETE ON memory_events
                   BEGIN SELECT RAISE(ABORT, 'memory events are append-only'); END"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_memory_proposals_status "
                "ON memory_proposals(status, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_memory_items_status "
                "ON memory_items(status, updated_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_memory_events_time "
                "ON memory_events(occurred_at DESC, id DESC)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _require_event_authorship_registry(connection: sqlite3.Connection) -> None:
        """Reject damaged workspace identity history while preserving true legacy DBs."""
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        migration_rows = []
        if "schema_migrations" in tables:
            try:
                migration_columns = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(schema_migrations)"
                    )
                }
                if not {"version", "name"}.issubset(migration_columns):
                    raise PermissionError(
                        "Memory events require a valid resource authorship migration marker"
                    )
                migration_rows = connection.execute(
                    "SELECT version, name, typeof(version) AS version_storage_class "
                    "FROM schema_migrations"
                ).fetchall()
                if any(
                    row["version_storage_class"] != "integer"
                    or not isinstance(row["version"], int)
                    for row in migration_rows
                ):
                    raise PermissionError(
                        "Memory events require a valid integer resource authorship migration marker"
                    )
                migration_versions = [row["version"] for row in migration_rows]
                if len(migration_versions) != len(set(migration_versions)):
                    raise PermissionError(
                        "Memory events require a unique resource authorship migration history"
                    )
            except (sqlite3.Error, ValueError, TypeError, KeyError, OverflowError) as exc:
                raise PermissionError(
                    "Memory events require a valid resource authorship migration marker"
                ) from exc
        else:
            migration_versions = []

        marker = next(
            (
                row for row in migration_rows
                if row["version"] == 5
            ),
            None,
        )
        workspace_migration_reached = any(
            version >= 5 for version in migration_versions
        )

        # Any surviving workspace identity primitive proves this is not a
        # pristine legacy database, even if most identity tables were dropped.
        identity_tables = {
            "principals",
            "workspaces",
            "workspace_memberships",
            "service_identities",
            "principal_credentials",
            "workspace_capability_grants",
            "workspace_invitations",
            "resource_authorship",
        }
        has_identity_marker = bool(tables & identity_tables)
        if "knowledge" in tables:
            knowledge_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(knowledge)")
            }
            has_identity_marker = has_identity_marker or "workspace_id" in knowledge_columns

        if not workspace_migration_reached and has_identity_marker:
            raise PermissionError(
                "Memory events require a valid resource authorship migration marker"
            )

        if not workspace_migration_reached:
            return

        if marker is None or marker["name"] != "resource_authorship_registry":
            raise PermissionError(
                "Memory events require a valid resource authorship migration marker"
            )

        registry = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        if registry is None:
            raise PermissionError(
                "Memory events require the resource authorship registry"
            )

    @staticmethod
    def _event(
        connection: sqlite3.Connection,
        *,
        event_type: str,
        actor: str,
        details: dict,
        proposal_id: str | None = None,
        memory_id: str | None = None,
        occurred_at: str,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_kind: str = "system",
        actor_id: str | None = None,
        visibility: str | None = None,
    ) -> None:
        MemoryStore._require_event_authorship_registry(connection)
        event_id = str(uuid4())
        connection.execute(
            """INSERT INTO memory_events(
                id, proposal_id, memory_id, event_type, actor, occurred_at, details, workspace_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id, proposal_id, memory_id, event_type, actor,
                occurred_at, json.dumps(details, ensure_ascii=False, sort_keys=True), workspace_id,
            ),
        )
        record_resource_authorship(
            connection, resource_type="memory_events", resource_id=event_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
            visibility=visibility or ("workspace" if actor_kind == "system" else "personal_private"),
            created_at=occurred_at,
        )

    def create_proposal(
        self,
        *,
        title: str,
        content: str,
        rationale: str,
        source_document_id: str | None = None,
        source_chunk_id: str | None = None,
        actor: str = "owner",
        connection: sqlite3.Connection | None = None,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
        actor_kind: str = "human",
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        """Create a pending proposal and attribute it to its actual initiator.

        When a caller supplies a connection, the insert and audit event join
        that caller's transaction. Agent Runtime uses this to fence writes
        inside the run's live-lease transaction.
        """
        if not actor.strip() or len(actor) > 128:
            raise ValueError("Memory proposal actor must contain 1-128 characters")
        # Agent-originated proposals are system/service work, not human owner actions.
        if actor != "owner" and (actor_id == OWNER_PRINCIPAL_ID or actor_id is None):
            actor_kind = "system"
            actor_id = None
        if not title.strip() or not content.strip() or not rationale.strip():
            raise ValueError("Memory proposal title, content, and rationale cannot be blank")
        if (source_document_id is None) != (source_chunk_id is None):
            raise ValueError("Document and chunk source references must be supplied together")
        if connection is not None:
            return self._create_proposal(
                connection,
                title=title,
                content=content,
                rationale=rationale,
                source_document_id=source_document_id,
                source_chunk_id=source_chunk_id,
                actor=actor,
                workspace_id=workspace_id, actor_id=actor_id, actor_kind=actor_kind,
                principal_id=principal_id,
            )
        with self._connect() as active_connection:
            return self._create_proposal(
                active_connection,
                title=title,
                content=content,
                rationale=rationale,
                source_document_id=source_document_id,
                source_chunk_id=source_chunk_id,
                actor=actor,
                workspace_id=workspace_id, actor_id=actor_id, actor_kind=actor_kind,
                principal_id=principal_id,
            )

    def _create_proposal(
        self,
        connection: sqlite3.Connection,
        *,
        title: str,
        content: str,
        rationale: str,
        source_document_id: str | None,
        source_chunk_id: str | None,
        actor: str,
        workspace_id: str,
        actor_id: str | None,
        actor_kind: str,
        principal_id: str | None,
    ) -> dict:
        proposal_id = str(uuid4())
        created_at = datetime.now(UTC).isoformat()
        if source_document_id is not None:
            source = connection.execute(
                """SELECT 1 FROM document_chunks
                   WHERE id = ? AND document_id = ? AND workspace_id = ?""",
                (source_chunk_id, source_document_id, workspace_id),
            ).fetchone()
            if source is None:
                raise LookupError("Source document chunk was not found")
            authorship_registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'resource_authorship'"
            ).fetchone()
            if authorship_registry is None:
                if principal_id != OWNER_PRINCIPAL_ID:
                    raise LookupError("Source document chunk was not found")
            else:
                visible_source = connection.execute(
                    """SELECT 1
                       FROM documents d
                       JOIN document_chunks c
                         ON c.document_id = d.id AND c.workspace_id = d.workspace_id
                       WHERE d.id = ? AND c.id = ?
                         AND d.workspace_id = ? AND c.workspace_id = ?
                         AND EXISTS (
                           SELECT 1 FROM resource_authorship a
                           WHERE a.resource_type = 'documents'
                             AND a.resource_id = d.id
                             AND a.workspace_id = d.workspace_id
                             AND (a.visibility != 'personal_private'
                                  OR (a.actor_kind = 'human' AND a.actor_id = ?))
                         )
                         AND EXISTS (
                           SELECT 1 FROM resource_authorship a
                           WHERE a.resource_type = 'document_chunks'
                             AND a.resource_id = c.id
                             AND a.workspace_id = c.workspace_id
                             AND (a.visibility != 'personal_private'
                                  OR (a.actor_kind = 'human' AND a.actor_id = ?))
                         )""",
                    (
                        source_document_id, source_chunk_id, workspace_id,
                        workspace_id, principal_id, principal_id,
                    ),
                ).fetchone()
                if visible_source is None:
                    raise LookupError("Source document chunk was not found")
        connection.execute(
            """INSERT INTO memory_proposals(
                id, title, content, rationale, source_document_id,
                source_chunk_id, status, created_at, workspace_id
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending_review', ?, ?)""",
            (
                proposal_id, title, content, rationale, source_document_id,
                source_chunk_id, created_at, workspace_id,
            ),
        )
        record_resource_authorship(
            connection, resource_type="memory_proposals", resource_id=proposal_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
            visibility="workspace" if actor_kind == "system" else "personal_private",
            created_at=created_at,
        )
        self._event(
            connection,
            event_type="proposal_created",
            actor=actor,
            details={"status": "pending_review"},
            proposal_id=proposal_id,
            occurred_at=created_at,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
        )
        row = connection.execute(
            "SELECT * FROM memory_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
        return dict(row)


    @staticmethod
    def _apply_private_scope(
        connection: sqlite3.Connection,
        sql: str,
        params: list[object],
        *,
        table_name: str,
        resource_type: str,
        principal_id: str | None,
    ) -> str:
        """Hide personal-private records unless the requesting principal authored them."""
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        if exists is None:
            has_schema_migrations = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
            ).fetchone() is not None
            if not has_schema_migrations and principal_id == OWNER_PRINCIPAL_ID:
                # Legacy single-owner databases predate workspace authorship metadata.
                return sql
            # Workspace scope cannot be established without authorship metadata.
            predicate = " AND 0 = 1"
            if " ORDER BY " in sql:
                base, ordering = sql.split(" ORDER BY ", 1)
                return base + predicate + " ORDER BY " + ordering
            return sql + predicate
        if exists is not None:
            predicate = f""" AND EXISTS (
                SELECT 1 FROM resource_authorship a
                WHERE a.resource_type = ?
                  AND a.resource_id = {table_name}.id
                  AND a.workspace_id = {table_name}.workspace_id
                  AND (a.visibility != 'personal_private'
                       OR (a.actor_kind = 'human' AND a.actor_id = ?))
            )"""
            if " ORDER BY " in sql:
                base, ordering = sql.split(" ORDER BY ", 1)
                sql = base + predicate + " ORDER BY " + ordering
            else:
                sql += predicate
            params.extend((resource_type, principal_id))
        return sql

    def get_proposal(
        self, proposal_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        if workspace_id is None:
            return None
        sql = "SELECT * FROM memory_proposals WHERE id = ?"
        params: list[object] = [proposal_id]
        sql += " AND workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            sql = self._apply_private_scope(
                connection, sql, params, table_name="memory_proposals",
                resource_type="memory_proposals", principal_id=principal_id,
            )
            row = connection.execute(sql, params).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _encode_cursor(
        timestamp: str, record_id: str, *, workspace_id: str, principal_id: str | None
    ) -> str:
        payload = json.dumps(
            {
                "v": 2,
                "timestamp": timestamp,
                "record_id": record_id,
                "workspace_id": workspace_id,
                "principal_id": principal_id,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_cursor(
        cursor: str, *, workspace_id: str, principal_id: str | None
    ) -> tuple[str, str]:
        try:
            if not cursor or len(cursor) > 1024:
                raise ValueError
            padded = cursor + "=" * (-len(cursor) % 4)
            payload = json.loads(
                base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
            )
            if (
                not isinstance(payload, dict)
                or payload.get("v") != 2
                or payload.get("workspace_id") != workspace_id
                or payload.get("principal_id") != principal_id
                or not isinstance(payload.get("timestamp"), str)
                or not payload["timestamp"]
                or not isinstance(payload.get("record_id"), str)
                or not payload["record_id"]
            ):
                raise ValueError
            return payload["timestamp"], payload["record_id"]
        except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
            raise ValueError("Invalid pagination cursor") from exc

    def list_proposals_page(
        self, status: str | None = None, limit: int = 30, cursor: str | None = None,
        *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        if workspace_id is None:
            return {"items": [], "next_cursor": None, "pending_count": 0}
        if not 1 <= limit <= 100:
            raise ValueError("Proposal limit must be between 1 and 100")
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        clauses.append("workspace_id = ?")
        params.append(workspace_id)
        if cursor:
            created_at, record_id = self._decode_cursor(
                cursor, workspace_id=workspace_id, principal_id=principal_id
            )
            clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
            params.extend((created_at, created_at, record_id))
        sql = "SELECT * FROM memory_proposals"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self._connect() as connection:
            sql = self._apply_private_scope(
                connection, sql, params, table_name="memory_proposals",
                resource_type="memory_proposals", principal_id=principal_id,
            )
            sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
            params.append(limit + 1)
            rows = connection.execute(sql, params).fetchall()
            count_sql = "SELECT COUNT(*) FROM memory_proposals WHERE status = 'pending_review'"
            count_params: list[object] = []
            count_sql += " AND workspace_id = ?"
            count_params.append(workspace_id)
            count_sql = self._apply_private_scope(
                connection, count_sql, count_params, table_name="memory_proposals",
                resource_type="memory_proposals", principal_id=principal_id,
            )
            pending_count = connection.execute(count_sql, count_params).fetchone()[0]
        has_more = len(rows) > limit
        items = [dict(row) for row in rows[:limit]]
        next_cursor = (
            self._encode_cursor(
                items[-1]["created_at"], items[-1]["id"],
                workspace_id=workspace_id, principal_id=principal_id,
            )
            if has_more and items else None
        )
        return {"items": items, "next_cursor": next_cursor, "pending_count": pending_count}

    def list_proposals(
        self, status: str | None = None, limit: int = 50, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        return self.list_proposals_page(
            status=status, limit=limit, workspace_id=workspace_id, principal_id=principal_id
        )["items"]

    @staticmethod
    def _require_approval_authority(
        connection: sqlite3.Connection,
        *,
        workspace_id: str,
        actor_id: str | None,
        principal_id: str | None,
    ) -> None:
        """Require a live human approval capability at the store boundary."""
        if actor_id is None:
            raise PermissionError("An active human principal is required for memory approval")
        if principal_id != actor_id:
            raise PermissionError("Memory approval actor must match the authenticated human principal")

        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        identity_tables = {"principals", "workspace_memberships"}
        if not identity_tables.intersection(tables):
            # Preserve the owner-only legacy store API for pre-workspace databases.
            if actor_id == OWNER_PRINCIPAL_ID and principal_id == OWNER_PRINCIPAL_ID:
                return
            raise PermissionError("An active human workspace member is required for memory approval")
        if not identity_tables.issubset(tables):
            raise PermissionError("Workspace identity schema is incomplete; memory approval is denied")

        membership = connection.execute(
            """SELECT membership.role
               FROM principals AS principal
               JOIN workspace_memberships AS membership
                 ON membership.principal_id = principal.id
               WHERE principal.id = ?
                 AND principal.kind = 'human'
                 AND principal.status = 'active'
                 AND membership.workspace_id = ?
                 AND membership.status = 'active'""",
            (actor_id, workspace_id),
        ).fetchone()
        if membership is None:
            raise PermissionError("An active human workspace member is required for memory approval")
        if membership["role"] in {"owner", "admin"}:
            return
        if membership["role"] == "reviewer":
            if "workspace_capability_grants" not in tables:
                raise PermissionError("Reviewer approval grants are unavailable; memory approval is denied")
            grant = connection.execute(
                """SELECT 1 FROM workspace_capability_grants
                   WHERE workspace_id = ? AND principal_id = ?
                     AND capability = 'memory:approve' AND revoked_at IS NULL""",
                (workspace_id, actor_id),
            ).fetchone()
            if grant is not None:
                return
        raise PermissionError("The active human principal lacks memory approval authority")

    def approve(
        self, proposal_id: str, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        approved_at = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if actor_id is None:
                raise PermissionError("An active human principal is required for memory approval")
            if principal_id != actor_id:
                raise PermissionError("Memory approval actor must match the authenticated human principal")
            # Validate the audit schema before private-scope filtering; a missing
            # authorship registry must not masquerade as a missing proposal.
            self._require_event_authorship_registry(connection)
            proposal_sql = "SELECT * FROM memory_proposals WHERE id = ? AND workspace_id = ?"
            proposal_params: list[object] = [proposal_id, workspace_id]
            proposal_sql = self._apply_private_scope(
                connection, proposal_sql, proposal_params,
                table_name="memory_proposals", resource_type="memory_proposals",
                principal_id=principal_id,
            )
            proposal = connection.execute(proposal_sql, proposal_params).fetchone()
            if proposal is None:
                raise LookupError("Memory proposal was not found")
            self._require_approval_authority(
                connection,
                workspace_id=workspace_id,
                actor_id=actor_id,
                principal_id=principal_id,
            )
            self._require_event_authorship_registry(connection)
            if proposal["status"] != "pending_review":
                raise ValueError("Only pending proposals can be approved")
            content_hash = hashlib.sha256(proposal["content"].encode("utf-8")).hexdigest()
            memory_id = str(uuid4())
            try:
                connection.execute(
                    """INSERT INTO memory_items(
                        id, proposal_id, title, content, content_hash, rationale,
                        source_document_id, source_chunk_id, status, created_at, updated_at, workspace_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
                    (
                        memory_id, proposal_id, proposal["title"], proposal["content"],
                        content_hash, proposal["rationale"], proposal["source_document_id"],
                        proposal["source_chunk_id"], approved_at, approved_at, workspace_id,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Identical content already exists in durable memory") from exc
            connection.execute(
                """UPDATE memory_proposals SET status = 'approved',
                   reviewed_at = ?, approved_memory_id = ? WHERE id = ?""",
                (approved_at, memory_id, proposal_id),
            )
            memory_actor_kind = "human" if actor_id is not None else "system"
            authorship_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            proposal_authorship = (
                connection.execute(
                    """SELECT visibility FROM resource_authorship
                       WHERE resource_type = 'memory_proposals' AND resource_id = ?
                         AND workspace_id = ?""", (proposal_id, workspace_id),
                ).fetchone()
                if authorship_table else None
            )
            inherited_visibility = (
                proposal_authorship["visibility"] if proposal_authorship else
                ("workspace" if memory_actor_kind == "system" else "personal_private")
            )
            record_resource_authorship(
                connection, resource_type="memory_items", resource_id=memory_id,
                workspace_id=workspace_id, actor_kind=memory_actor_kind,
                actor_id=actor_id, visibility=inherited_visibility, created_at=approved_at,
            )
            self._event(
                connection,
                event_type="proposal_approved",
                actor="owner",
                details={"status": "active"},
                proposal_id=proposal_id,
                memory_id=memory_id,
                occurred_at=approved_at,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id, visibility=inherited_visibility,
            )
        return self.get_memory(
            memory_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def reject(
        self, proposal_id: str, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        rejected_at = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if actor_id is None:
                raise PermissionError("An active human principal is required for memory approval")
            if principal_id != actor_id:
                raise PermissionError("Memory approval actor must match the authenticated human principal")
            # Reject damaged audit schema before private-scope filtering.
            self._require_event_authorship_registry(connection)
            proposal_sql = "SELECT status FROM memory_proposals WHERE id = ? AND workspace_id = ?"
            proposal_params: list[object] = [proposal_id, workspace_id]
            proposal_sql = self._apply_private_scope(
                connection, proposal_sql, proposal_params,
                table_name="memory_proposals", resource_type="memory_proposals",
                principal_id=principal_id,
            )
            proposal = connection.execute(proposal_sql, proposal_params).fetchone()
            if proposal is None:
                raise LookupError("Memory proposal was not found")
            self._require_approval_authority(
                connection,
                workspace_id=workspace_id,
                actor_id=actor_id,
                principal_id=principal_id,
            )
            self._require_event_authorship_registry(connection)
            if proposal["status"] != "pending_review":
                raise ValueError("Only pending proposals can be rejected")
            connection.execute(
                """UPDATE memory_proposals SET status = 'rejected', reviewed_at = ?
                   WHERE id = ? AND workspace_id = ?""",
                (rejected_at, proposal_id, workspace_id),
            )
            authorship_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            proposal_authorship = (
                connection.execute(
                    """SELECT visibility FROM resource_authorship
                       WHERE resource_type = 'memory_proposals' AND resource_id = ?
                         AND workspace_id = ?""", (proposal_id, workspace_id),
                ).fetchone()
                if authorship_table else None
            )
            inherited_visibility = proposal_authorship["visibility"] if proposal_authorship else "personal_private"
            self._event(
                connection, event_type="proposal_rejected", actor="owner",
                details={"status": "rejected"}, proposal_id=proposal_id,
                occurred_at=rejected_at, workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id, visibility=inherited_visibility,
            )
        return self.get_proposal(
            proposal_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def get_memory(
        self, memory_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        if workspace_id is None:
            return None
        sql = "SELECT * FROM memory_items WHERE id = ?"
        params: list[object] = [memory_id]
        sql += " AND workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            sql = self._apply_private_scope(
                connection, sql, params, table_name="memory_items",
                resource_type="memory_items", principal_id=principal_id,
            )
            row = connection.execute(sql, params).fetchone()
        return dict(row) if row else None

    def list_memories_page(
        self, status: str | None = None, limit: int = 30, cursor: str | None = None,
        *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        if workspace_id is None:
            return {"items": [], "next_cursor": None}
        if not 1 <= limit <= 100:
            raise ValueError("Memory limit must be between 1 and 100")
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        clauses.append("workspace_id = ?")
        params.append(workspace_id)
        if cursor:
            updated_at, record_id = self._decode_cursor(
                cursor, workspace_id=workspace_id, principal_id=principal_id
            )
            clauses.append("(updated_at < ? OR (updated_at = ? AND id < ?))")
            params.extend((updated_at, updated_at, record_id))
        sql = "SELECT * FROM memory_items"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self._connect() as connection:
            sql = self._apply_private_scope(
                connection, sql, params, table_name="memory_items",
                resource_type="memory_items", principal_id=principal_id,
            )
            sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
            params.append(limit + 1)
            rows = connection.execute(sql, params).fetchall()
        has_more = len(rows) > limit
        items = [dict(row) for row in rows[:limit]]
        next_cursor = (
            self._encode_cursor(
                items[-1]["updated_at"], items[-1]["id"],
                workspace_id=workspace_id, principal_id=principal_id,
            )
            if has_more and items else None
        )
        return {"items": items, "next_cursor": next_cursor}

    def list_memories(
        self, status: str | None = None, limit: int = 50, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        return self.list_memories_page(
            status=status, limit=limit, workspace_id=workspace_id,
            principal_id=principal_id,
        )["items"]

    def set_archived(
        self, memory_id: str, archived: bool, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str = OWNER_PRINCIPAL_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        occurred_at = datetime.now(UTC).isoformat()
        target = "archived" if archived else "active"
        with self._connect() as connection:
            self._require_event_authorship_registry(connection)
            row_sql = "SELECT status FROM memory_items WHERE id = ? AND workspace_id = ?"
            row_params: list[object] = [memory_id, workspace_id]
            row_sql = self._apply_private_scope(
                connection, row_sql, row_params, table_name="memory_items",
                resource_type="memory_items", principal_id=principal_id,
            )
            row = connection.execute(row_sql, row_params).fetchone()
            if row is None:
                return None
            if row["status"] == target:
                raise ValueError(f"Memory is already {target}")
            connection.execute(
                """UPDATE memory_items SET status = ?, updated_at = ?
                   WHERE id = ? AND workspace_id = ?""",
                (target, occurred_at, memory_id, workspace_id),
            )
            authorship_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            item_authorship = (
                connection.execute(
                    """SELECT visibility FROM resource_authorship
                       WHERE resource_type = 'memory_items' AND resource_id = ?
                         AND workspace_id = ?""", (memory_id, workspace_id),
                ).fetchone()
                if authorship_table else None
            )
            inherited_visibility = item_authorship["visibility"] if item_authorship else "personal_private"
            self._event(
                connection, event_type="memory_archived" if archived else "memory_restored",
                actor="owner", details={"status": target}, memory_id=memory_id,
                occurred_at=occurred_at, workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id, visibility=inherited_visibility,
            )
        return self.get_memory(
            memory_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def list_events(
        self, proposal_id: str | None = None, memory_id: str | None = None, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if workspace_id is None:
            return []
        if proposal_id is not None and memory_id is not None:
            raise ValueError("Filter by proposal or memory, not both")
        clauses: list[str] = []
        params: list[object] = []
        if proposal_id is not None:
            clauses.append("proposal_id = ?")
            params.append(proposal_id)
        elif memory_id is not None:
            clauses.append("memory_id = ?")
            params.append(memory_id)
        if workspace_id is not None:
            clauses.append("workspace_id = ?")
            params.append(workspace_id)
        # An event may reference both a proposal and an approved memory. SQLite's
        # individual foreign keys do not guarantee those parents belong to the
        # event's workspace, so validate every populated parent edge at read time.
        clauses.extend(
            [
                """(proposal_id IS NULL OR EXISTS (
                    SELECT 1 FROM memory_proposals AS proposal
                    WHERE proposal.id = memory_events.proposal_id
                      AND proposal.workspace_id = memory_events.workspace_id
                ))""",
                """(memory_id IS NULL OR EXISTS (
                    SELECT 1 FROM memory_items AS memory
                    WHERE memory.id = memory_events.memory_id
                      AND memory.workspace_id = memory_events.workspace_id
                ))""",
            ]
        )
        sql = "SELECT * FROM memory_events"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += (
            " ORDER BY occurred_at, id"
            if proposal_id is not None or memory_id is not None
            else " ORDER BY occurred_at DESC, id DESC LIMIT 100"
        )
        with self._connect() as connection:
            # Event reads must reject the same damaged identity history as writes.
            self._require_event_authorship_registry(connection)
            sql = self._apply_private_scope(
                connection, sql, params, table_name="memory_events",
                resource_type="memory_events", principal_id=principal_id,
            )
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]
