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
    def _authorship_registry_ready(connection: sqlite3.Connection) -> bool:
        return connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone() is not None

    def _visible_rows(
        self,
        connection: sqlite3.Connection,
        resource_type: str,
        rows: list[sqlite3.Row],
        principal_id: str | None,
    ) -> list[sqlite3.Row]:
        if not rows or not self._authorship_registry_ready(connection):
            return []
        ids = [row["id"] for row in rows]
        placeholders = ",".join("?" for _ in ids)
        authors = connection.execute(
            f"""SELECT resource_id, workspace_id, actor_kind, actor_id, visibility
                FROM resource_authorship
                WHERE resource_type = ? AND resource_id IN ({placeholders})""",
            [resource_type, *ids],
        ).fetchall()
        by_id = {
            author["resource_id"]: author
            for author in authors
        }
        visible: list[sqlite3.Row] = []
        for row in rows:
            author = by_id.get(row["id"])
            if author is None or author["workspace_id"] != row["workspace_id"]:
                continue
            if author["visibility"] != "personal_private" or (
                principal_id is not None
                and (
                    (author["actor_kind"] == "human" and author["actor_id"] == principal_id)
                    or (
                        resource_type in {"memory_proposals", "memory_items"}
                        and author["actor_kind"] == "system"
                        and principal_id == OWNER_PRINCIPAL_ID
                    )
                )
            ):
                visible.append(row)
        return visible

    def _resource_visible(
        self,
        connection: sqlite3.Connection,
        resource_type: str,
        resource_id: str,
        workspace_id: str,
        principal_id: str | None,
    ) -> bool:
        if resource_type not in {"memory_proposals", "memory_items"}:
            return False
        rows = connection.execute(
            f"SELECT id, workspace_id FROM {resource_type} WHERE id = ? AND workspace_id = ?",
            (resource_id, workspace_id),
        ).fetchall()
        return bool(self._visible_rows(connection, resource_type, rows, principal_id))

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
        workspace_id: str,
        actor_kind: str = "system",
        actor_id: str | None = None,
    ) -> None:
        event_id = str(uuid4())
        connection.execute(
            """INSERT INTO memory_events(
                id, proposal_id, memory_id, event_type, actor, occurred_at, details,
                workspace_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id, proposal_id, memory_id, event_type, actor,
                occurred_at, json.dumps(details, ensure_ascii=False, sort_keys=True), workspace_id,
            ),
        )
        recorded = record_resource_authorship(
            connection, resource_type="memory_events", resource_id=event_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
            visibility="personal_private",
            created_at=occurred_at,
        )
        if not recorded:
            raise RuntimeError("Memory event authorship registry is required for writes")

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
        workspace_id: str,
        actor_id: str | None,
        access_principal_id: str | None = None,
        actor_kind: str = "human",
    ) -> dict:
        """Create a pending proposal and attribute it to its actual initiator.

        When a caller supplies a connection, the insert and audit event join
        that caller's transaction. Agent Runtime uses this to fence writes
        inside the run's live-lease transaction.
        """
        if not workspace_id:
            raise ValueError("Memory proposal creation requires a non-empty workspace scope")
        if not actor.strip() or len(actor) > 128:
            raise ValueError("Memory proposal actor must contain 1-128 characters")
        # Agent-originated proposals are system/service work, not human owner actions.
        if actor != "owner" and (actor_id == OWNER_PRINCIPAL_ID or actor_id is None):
            actor_kind = "system"
            actor_id = None
        if actor_kind == "human" and (not actor_id or not actor_id.strip()):
            raise ValueError("Memory proposal creation requires an explicit actor identity")
        # Direct human store callers may omit the separate access principal.
        # The validated actor identity is then the source-access principal.
        source_access_principal_id = (
            access_principal_id
            if access_principal_id is not None
            else actor_id if actor_kind == "human" else None
        )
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
                workspace_id=workspace_id, actor_id=actor_id,
                access_principal_id=source_access_principal_id, actor_kind=actor_kind,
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
                workspace_id=workspace_id, actor_id=actor_id,
                access_principal_id=source_access_principal_id, actor_kind=actor_kind,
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
        access_principal_id: str | None,
        actor_kind: str,
    ) -> dict:
        proposal_id = str(uuid4())
        created_at = datetime.now(UTC).isoformat()
        if source_document_id is not None:
            source = connection.execute(
                """SELECT 1
                   FROM document_chunks AS chunks
                   JOIN documents AS documents
                     ON documents.id = chunks.document_id
                    AND documents.workspace_id = chunks.workspace_id
                   JOIN resource_authorship AS document_authorship
                     ON document_authorship.resource_type = 'documents'
                    AND document_authorship.resource_id = documents.id
                    AND document_authorship.workspace_id = documents.workspace_id
                   JOIN resource_authorship AS chunk_authorship
                     ON chunk_authorship.resource_type = 'document_chunks'
                    AND chunk_authorship.resource_id = chunks.id
                    AND chunk_authorship.workspace_id = chunks.workspace_id
                   WHERE chunks.id = ? AND chunks.document_id = ?
                     AND chunks.workspace_id = ?
                     AND (
                         document_authorship.visibility != 'personal_private'
                         OR (? IS NOT NULL AND document_authorship.actor_kind = 'human'
                             AND document_authorship.actor_id = ?)
                     )
                     AND (
                         chunk_authorship.visibility != 'personal_private'
                         OR (? IS NOT NULL AND chunk_authorship.actor_kind = 'human'
                             AND chunk_authorship.actor_id = ?)
                     )""",
                (
                    source_chunk_id, source_document_id, workspace_id,
                    access_principal_id, access_principal_id,
                    access_principal_id, access_principal_id,
                ),
            ).fetchone()
            if source is None:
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
        recorded = record_resource_authorship(
            connection, resource_type="memory_proposals", resource_id=proposal_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
            visibility="personal_private" if actor_kind == "human" else "workspace",
            created_at=created_at,
        )
        if not recorded:
            raise RuntimeError("Memory proposal authorship registry is required for writes")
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

    def get_proposal(self, proposal_id: str, *, workspace_id: str, principal_id: str | None) -> dict | None:
        if not workspace_id:
            raise ValueError("Memory reads require a non-empty workspace scope")
        with self._connect() as connection:
            if not self._authorship_registry_ready(connection):
                return None
            rows = connection.execute("SELECT * FROM memory_proposals WHERE id = ? AND workspace_id = ?", (proposal_id, workspace_id)).fetchall()
            visible = self._visible_rows(connection, "memory_proposals", rows, principal_id)
        return dict(visible[0]) if visible else None

    @staticmethod
    def _encode_cursor(
        timestamp: str,
        record_id: str,
        *,
        workspace_id: str,
        principal_id: str | None,
        status: str | None,
    ) -> str:
        if not workspace_id:
            raise ValueError("Memory pagination cursor requires an explicit workspace scope")
        scope_digest = hashlib.sha256(
            json.dumps(
                [workspace_id, principal_id, status],
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        payload = {
            "version": 2,
            "timestamp": timestamp,
            "record_id": record_id,
            "scope_digest": scope_digest,
        }
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_cursor(
        cursor: str,
        *,
        workspace_id: str,
        principal_id: str | None,
        status: str | None,
    ) -> tuple[str, str]:
        try:
            if not cursor or len(cursor) > 512:
                raise ValueError
            padded = cursor + "=" * (-len(cursor) % 4)
            raw = base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
            payload = json.loads(raw)
            if not isinstance(payload, dict) or payload.get("version") != 2:
                raise ValueError
            expected_scope_digest = hashlib.sha256(
                json.dumps(
                    [workspace_id, principal_id, status],
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            ).hexdigest()
            if payload.get("scope_digest") != expected_scope_digest:
                raise ValueError(
                    "Memory pagination cursor does not match the selected workspace, principal, or status"
                )
            timestamp = payload.get("timestamp")
            record_id = payload.get("record_id")
            if not isinstance(timestamp, str) or not timestamp:
                raise ValueError
            if not isinstance(record_id, str) or not record_id:
                raise ValueError
            return timestamp, record_id
        except (ValueError, UnicodeDecodeError, binascii.Error, TypeError) as exc:
            raise ValueError("Invalid memory pagination cursor or scope") from exc

    def list_proposals_page(self, status: str | None = None, limit: int = 30, cursor: str | None = None, *, workspace_id: str, principal_id: str | None) -> dict:
        if not workspace_id:
            raise ValueError("Memory reads require a non-empty workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Proposal limit must be between 1 and 100")
        with self._connect() as connection:
            if not self._authorship_registry_ready(connection):
                return {"items": [], "next_cursor": None, "pending_count": 0}
            rows = connection.execute(
                "SELECT * FROM memory_proposals WHERE workspace_id = ? "
                "ORDER BY created_at DESC, id DESC",
                (workspace_id,),
            ).fetchall()
            all_visible = self._visible_rows(
                connection, "memory_proposals", rows, principal_id
            )
        pending_count = sum(row["status"] == "pending_review" for row in all_visible)
        visible = [
            row for row in all_visible
            if status is None or row["status"] == status
        ]
        if cursor:
            created_at, record_id = self._decode_cursor(
                cursor,
                workspace_id=workspace_id,
                principal_id=principal_id,
                status=status,
            )
            visible = [row for row in visible if (row["created_at"], row["id"]) < (created_at, record_id)]
        page = visible[:limit]
        next_cursor = self._encode_cursor(
            page[-1]["created_at"],
            page[-1]["id"],
            workspace_id=workspace_id,
            principal_id=principal_id,
            status=status,
        ) if len(visible) > limit and page else None
        return {"items": [dict(row) for row in page], "next_cursor": next_cursor, "pending_count": pending_count}

    def list_proposals(
        self, status: str | None = None, limit: int = 50, *,
        workspace_id: str,
        principal_id: str | None,
    ) -> list[dict]:
        return self.list_proposals_page(status=status, limit=limit, workspace_id=workspace_id, principal_id=principal_id)["items"]

    def approve(
        self, proposal_id: str, *,
        workspace_id: str,
        actor_id: str,
    ) -> dict:
        if not workspace_id or not actor_id or not actor_id.strip():
            raise ValueError("Memory approval requires explicit workspace and actor identity")
        if self.get_proposal(proposal_id, workspace_id=workspace_id, principal_id=actor_id) is None:
            raise LookupError("Memory proposal was not found")
        approved_at = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            proposal = connection.execute(
                """SELECT * FROM memory_proposals
                   WHERE id = ? AND workspace_id = ?""",
                (proposal_id, workspace_id),
            ).fetchone()
            if proposal is None:
                raise LookupError("Memory proposal was not found")
            if proposal["status"] != "pending_review":
                raise ValueError("Only pending proposals can be approved")
            content_hash = hashlib.sha256(proposal["content"].encode("utf-8")).hexdigest()
            memory_id = str(uuid4())
            try:
                connection.execute(
                    """INSERT INTO memory_items(
                        id, proposal_id, title, content, content_hash, rationale,
                        source_document_id, source_chunk_id, status, created_at, updated_at,
                        workspace_id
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
            recorded = record_resource_authorship(
                connection, resource_type="memory_items", resource_id=memory_id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="personal_private",
                created_at=approved_at,
            )
            if not recorded:
                raise RuntimeError("Memory item authorship registry is required for writes")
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
                actor_id=actor_id,
            )
        return self.get_memory(memory_id, workspace_id=workspace_id, principal_id=actor_id)

    def reject(
        self, proposal_id: str, *,
        workspace_id: str,
        actor_id: str,
    ) -> dict:
        if not workspace_id or not actor_id or not actor_id.strip():
            raise ValueError("Memory rejection requires explicit workspace and actor identity")
        if self.get_proposal(proposal_id, workspace_id=workspace_id, principal_id=actor_id) is None:
            raise LookupError("Memory proposal was not found")
        rejected_at = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            proposal = connection.execute(
                """SELECT status FROM memory_proposals
                   WHERE id = ? AND workspace_id = ?""",
                (proposal_id, workspace_id),
            ).fetchone()
            if proposal is None:
                raise LookupError("Memory proposal was not found")
            if proposal["status"] != "pending_review":
                raise ValueError("Only pending proposals can be rejected")
            connection.execute(
                """UPDATE memory_proposals SET status = 'rejected', reviewed_at = ?
                   WHERE id = ? AND workspace_id = ?""",
                (rejected_at, proposal_id, workspace_id),
            )
            self._event(
                connection,
                event_type="proposal_rejected",
                actor="owner",
                details={"status": "rejected"},
                proposal_id=proposal_id,
                occurred_at=rejected_at,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
            )
        return self.get_proposal(proposal_id, workspace_id=workspace_id, principal_id=actor_id)

    def get_memory(self, memory_id: str, *, workspace_id: str, principal_id: str | None) -> dict | None:
        if not workspace_id:
            raise ValueError("Memory reads require a non-empty workspace scope")
        with self._connect() as connection:
            if not self._authorship_registry_ready(connection):
                return None
            rows = connection.execute("SELECT * FROM memory_items WHERE id = ? AND workspace_id = ?", (memory_id, workspace_id)).fetchall()
            visible = self._visible_rows(connection, "memory_items", rows, principal_id)
        return dict(visible[0]) if visible else None

    def list_memories_page(self, status: str | None = None, limit: int = 30, cursor: str | None = None, *, workspace_id: str, principal_id: str | None) -> dict:
        if not workspace_id:
            raise ValueError("Memory reads require a non-empty workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Memory limit must be between 1 and 100")
        sql = "SELECT * FROM memory_items WHERE workspace_id = ?"
        params: list[object] = [workspace_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY updated_at DESC, id DESC"
        with self._connect() as connection:
            if not self._authorship_registry_ready(connection):
                return {"items": [], "next_cursor": None}
            rows = connection.execute(sql, params).fetchall()
            visible = self._visible_rows(connection, "memory_items", rows, principal_id)
        if cursor:
            updated_at, record_id = self._decode_cursor(
                cursor,
                workspace_id=workspace_id,
                principal_id=principal_id,
                status=status,
            )
            visible = [row for row in visible if (row["updated_at"], row["id"]) < (updated_at, record_id)]
        page = visible[:limit]
        next_cursor = self._encode_cursor(
            page[-1]["updated_at"],
            page[-1]["id"],
            workspace_id=workspace_id,
            principal_id=principal_id,
            status=status,
        ) if len(visible) > limit and page else None
        return {"items": [dict(row) for row in page], "next_cursor": next_cursor}

    def list_memories(
        self, status: str | None = None, limit: int = 50, *,
        workspace_id: str,
        principal_id: str | None,
    ) -> list[dict]:
        return self.list_memories_page(status=status, limit=limit, workspace_id=workspace_id, principal_id=principal_id)["items"]

    def set_archived(
        self, memory_id: str, archived: bool, *,
        workspace_id: str,
        actor_id: str,
    ) -> dict | None:
        if not workspace_id or not actor_id or not actor_id.strip():
            raise ValueError("Memory archive lifecycle requires explicit workspace and actor identity")
        if self.get_memory(memory_id, workspace_id=workspace_id, principal_id=actor_id) is None:
            return None
        occurred_at = datetime.now(UTC).isoformat()
        target = "archived" if archived else "active"
        with self._connect() as connection:
            row = connection.execute(
                """SELECT status FROM memory_items
                   WHERE id = ? AND workspace_id = ?""",
                (memory_id, workspace_id),
            ).fetchone()
            if row is None:
                return None
            if row["status"] == target:
                raise ValueError(f"Memory is already {target}")
            connection.execute(
                """UPDATE memory_items SET status = ?, updated_at = ?
                   WHERE id = ? AND workspace_id = ?""",
                (target, occurred_at, memory_id, workspace_id),
            )
            self._event(
                connection,
                event_type="memory_archived" if archived else "memory_restored",
                actor="owner",
                details={"status": target},
                memory_id=memory_id,
                occurred_at=occurred_at,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
            )
        return self.get_memory(memory_id, workspace_id=workspace_id, principal_id=actor_id)

    def list_events(self, proposal_id: str | None = None, memory_id: str | None = None, *, workspace_id: str, principal_id: str | None) -> list[dict]:
        if not workspace_id:
            raise ValueError("Memory event reads require a non-empty workspace scope")
        if proposal_id is not None and memory_id is not None:
            raise ValueError("Filter by proposal or memory, not both")
        clauses = ["workspace_id = ?"]
        params: list[object] = [workspace_id]
        if proposal_id is not None:
            clauses.append("proposal_id = ?")
            params.append(proposal_id)
        elif memory_id is not None:
            clauses.append("memory_id = ?")
            params.append(memory_id)
        with self._connect() as connection:
            if not self._authorship_registry_ready(connection):
                return []
            rows = connection.execute("SELECT * FROM memory_events WHERE " + " AND ".join(clauses) + " ORDER BY occurred_at DESC, id DESC LIMIT 500", params).fetchall()
            result = []
            for event in rows:
                author = connection.execute(
                    """SELECT actor_kind, actor_id, visibility, workspace_id
                       FROM resource_authorship
                       WHERE resource_type = 'memory_events' AND resource_id = ?""",
                    (event["id"],),
                ).fetchone()
                if author is None or author["workspace_id"] != workspace_id:
                    continue
                if author["visibility"] == "personal_private":
                    if author["actor_kind"] == "human" and author["actor_id"] != principal_id:
                        continue
                    if author["actor_kind"] not in {"human", "system"}:
                        continue
                parent_type = "memory_proposals" if event["proposal_id"] else "memory_items"
                parent_id = event["proposal_id"] or event["memory_id"]
                if self._resource_visible(connection, parent_type, parent_id, workspace_id, principal_id):
                    result.append(dict(event))
        result.sort(key=lambda item: (item["occurred_at"], item["id"]), reverse=proposal_id is None and memory_id is None)
        return result[:100]

