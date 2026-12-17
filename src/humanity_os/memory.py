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
        record_resource_authorship(
            connection, resource_type="memory_events", resource_id=event_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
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
    ) -> dict:
        proposal_id = str(uuid4())
        created_at = datetime.now(UTC).isoformat()
        if source_document_id is not None:
            authorship_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if authorship_table is None:
                raise LookupError("Source document chunk was not found")
            source = connection.execute(
                """SELECT 1 FROM document_chunks AS chunk
                   JOIN resource_authorship AS authorship
                     ON authorship.resource_type = 'document_chunks'
                    AND authorship.resource_id = chunk.id
                    AND authorship.workspace_id = chunk.workspace_id
                   WHERE chunk.id = ? AND chunk.document_id = ?
                     AND chunk.workspace_id = ?
                     AND (
                         authorship.visibility = 'workspace'
                         OR (
                             authorship.visibility = 'personal_private'
                             AND (
                                 (authorship.actor_kind = 'human' AND authorship.actor_id = ?)
                                 OR (authorship.actor_kind = 'system' AND ? = ?)
                             )
                         )
                     )""",
                (
                    source_chunk_id, source_document_id, workspace_id,
                    actor_id, actor_id, OWNER_PRINCIPAL_ID,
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
        record_resource_authorship(
            connection, resource_type="memory_proposals", resource_id=proposal_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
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

    def get_proposal(
        self, proposal_id: str, *, workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> dict | None:
        if workspace_id is None or principal_id is None:
            return None
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_authorship'"
            ).fetchone() is None:
                return None
            row = connection.execute(
                """SELECT proposal.* FROM memory_proposals AS proposal
                   WHERE proposal.id = ? AND proposal.workspace_id = ?
                     AND EXISTS (
                         SELECT 1 FROM resource_authorship AS authorship
                         WHERE authorship.resource_type = 'memory_proposals'
                           AND authorship.resource_id = proposal.id
                           AND authorship.workspace_id = proposal.workspace_id
                           AND (
                               authorship.visibility = 'workspace'
                               OR (
                                   authorship.visibility = 'personal_private'
                                   AND (authorship.actor_id = ? OR (authorship.actor_kind = 'system' AND ? = ?))
                               )
                           )
                     )""",
                (proposal_id, workspace_id, principal_id, principal_id, OWNER_PRINCIPAL_ID),
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _encode_cursor(timestamp: str, record_id: str) -> str:
        raw = f"{timestamp}|{record_id}".encode()
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_cursor(cursor: str) -> tuple[str, str]:
        try:
            if not cursor or len(cursor) > 512:
                raise ValueError
            padded = cursor + "=" * (-len(cursor) % 4)
            raw = base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
            timestamp, record_id = raw.split("|", 1)
            if not timestamp or not record_id:
                raise ValueError
            return timestamp, record_id
        except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
            raise ValueError("Invalid pagination cursor") from exc

    def list_proposals_page(
        self, status: str | None = None, limit: int = 30, cursor: str | None = None,
        *, workspace_id: str | None = None, principal_id: str | None = None,
    ) -> dict:
        if not 1 <= limit <= 100:
            raise ValueError("Proposal limit must be between 1 and 100")
        if workspace_id is None or principal_id is None:
            return {"items": [], "next_cursor": None, "pending_count": 0}
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_authorship'"
            ).fetchone() is None:
                return {"items": [], "next_cursor": None, "pending_count": 0}
            clauses = [
                "proposal.workspace_id = ?",
                """EXISTS (
                    SELECT 1 FROM resource_authorship AS authorship
                    WHERE authorship.resource_type = 'memory_proposals'
                      AND authorship.resource_id = proposal.id
                      AND authorship.workspace_id = proposal.workspace_id
                      AND (
                          authorship.visibility = 'workspace'
                          OR (
                              authorship.visibility = 'personal_private'
                              AND (authorship.actor_id = ? OR (authorship.actor_kind = 'system' AND ? = ?))
                          )
                      )
                )""",
            ]
            params: list[object] = [workspace_id, principal_id, principal_id, OWNER_PRINCIPAL_ID]
            if status is not None:
                clauses.append("proposal.status = ?")
                params.append(status)
            if cursor:
                created_at, record_id = self._decode_cursor(cursor)
                clauses.append("(proposal.created_at < ? OR (proposal.created_at = ? AND proposal.id < ?))")
                params.extend((created_at, created_at, record_id))
            rows = connection.execute(
                "SELECT proposal.* FROM memory_proposals AS proposal WHERE "
                + " AND ".join(clauses)
                + " ORDER BY proposal.created_at DESC, proposal.id DESC LIMIT ?",
                [*params, limit + 1],
            ).fetchall()
            pending_count = connection.execute(
                """SELECT COUNT(*) FROM memory_proposals AS proposal
                   WHERE proposal.workspace_id = ? AND proposal.status = 'pending_review'
                     AND EXISTS (
                         SELECT 1 FROM resource_authorship AS authorship
                         WHERE authorship.resource_type = 'memory_proposals'
                           AND authorship.resource_id = proposal.id
                           AND authorship.workspace_id = proposal.workspace_id
                           AND (
                               authorship.visibility = 'workspace'
                               OR (
                                   authorship.visibility = 'personal_private'
                                   AND (authorship.actor_id = ? OR (authorship.actor_kind = 'system' AND ? = ?))
                               )
                           )
                     )""",
                (workspace_id, principal_id, principal_id, OWNER_PRINCIPAL_ID),
            ).fetchone()[0]
        has_more = len(rows) > limit
        items = [dict(row) for row in rows[:limit]]
        next_cursor = (
            self._encode_cursor(items[-1]["created_at"], items[-1]["id"])
            if has_more and items else None
        )
        return {"items": items, "next_cursor": next_cursor, "pending_count": pending_count}

    def list_proposals(
        self, status: str | None = None, limit: int = 50, *,
        workspace_id: str | None = None, principal_id: str | None = None,
    ) -> list[dict]:
        return self.list_proposals_page(
            status=status, limit=limit, workspace_id=workspace_id,
            principal_id=principal_id,
        )["items"]

    def approve(
        self, proposal_id: str, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        approved_at = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            proposal = connection.execute(
                """SELECT proposal.*, authorship.actor_kind AS resource_actor_kind,
                          authorship.actor_id AS resource_actor_id
                   FROM memory_proposals AS proposal
                   LEFT JOIN resource_authorship AS authorship
                     ON authorship.resource_type = 'memory_proposals'
                    AND authorship.resource_id = proposal.id
                    AND authorship.workspace_id = proposal.workspace_id
                   WHERE proposal.id = ? AND proposal.workspace_id = ?""",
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
            # Approval changes proposal state, not its author or privacy boundary.
            source_actor_kind = proposal["resource_actor_kind"] or (
                "human" if actor_id is not None else "system"
            )
            source_actor_id = proposal["resource_actor_id"]
            if source_actor_kind != "system" and source_actor_id is None:
                source_actor_id = actor_id
            record_resource_authorship(
                connection, resource_type="memory_items", resource_id=memory_id,
                workspace_id=workspace_id,
                actor_kind=source_actor_kind,
                actor_id=source_actor_id,
                created_at=approved_at,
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
                actor_id=actor_id,
            )
        return self.get_memory(
            memory_id, workspace_id=workspace_id,
            principal_id=source_actor_id,
        )

    def reject(
        self, proposal_id: str, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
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

    def get_memory(
        self, memory_id: str, *, workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> dict | None:
        if workspace_id is None or principal_id is None:
            return None
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_authorship'"
            ).fetchone() is None:
                return None
            row = connection.execute(
                """SELECT item.* FROM memory_items AS item
                   JOIN memory_proposals AS proposal
                     ON proposal.id = item.proposal_id
                    AND proposal.workspace_id = item.workspace_id
                   WHERE item.id = ? AND item.workspace_id = ?
                     AND EXISTS (
                         SELECT 1 FROM resource_authorship AS authorship
                         WHERE authorship.resource_type = 'memory_items'
                           AND authorship.resource_id = item.id
                           AND authorship.workspace_id = item.workspace_id
                           AND (
                               authorship.visibility = 'workspace'
                               OR (
                                   authorship.visibility = 'personal_private'
                                   AND (authorship.actor_id = ? OR (authorship.actor_kind = 'system' AND ? = ?))
                               )
                           )
                     )""",
                (memory_id, workspace_id, principal_id, principal_id, OWNER_PRINCIPAL_ID),
            ).fetchone()
        return dict(row) if row else None

    def list_memories_page(
        self, status: str | None = None, limit: int = 30, cursor: str | None = None,
        *, workspace_id: str | None = None, principal_id: str | None = None,
    ) -> dict:
        if not 1 <= limit <= 100:
            raise ValueError("Memory limit must be between 1 and 100")
        if workspace_id is None or principal_id is None:
            return {"items": [], "next_cursor": None}
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_authorship'"
            ).fetchone() is None:
                return {"items": [], "next_cursor": None}
            clauses = [
                "item.workspace_id = ?",
                """EXISTS (
                    SELECT 1 FROM resource_authorship AS authorship
                    WHERE authorship.resource_type = 'memory_items'
                      AND authorship.resource_id = item.id
                      AND authorship.workspace_id = item.workspace_id
                      AND (
                          authorship.visibility = 'workspace'
                          OR (
                              authorship.visibility = 'personal_private'
                              AND (authorship.actor_id = ? OR (authorship.actor_kind = 'system' AND ? = ?))
                          )
                      )
                )""",
                """EXISTS (
                    SELECT 1 FROM memory_proposals AS proposal
                    WHERE proposal.id = item.proposal_id
                      AND proposal.workspace_id = item.workspace_id
                )""",
            ]
            params: list[object] = [workspace_id, principal_id, principal_id, OWNER_PRINCIPAL_ID]
            if status is not None:
                clauses.append("item.status = ?")
                params.append(status)
            if cursor:
                updated_at, record_id = self._decode_cursor(cursor)
                clauses.append("(item.updated_at < ? OR (item.updated_at = ? AND item.id < ?))")
                params.extend((updated_at, updated_at, record_id))
            rows = connection.execute(
                "SELECT item.* FROM memory_items AS item WHERE "
                + " AND ".join(clauses)
                + " ORDER BY item.updated_at DESC, item.id DESC LIMIT ?",
                [*params, limit + 1],
            ).fetchall()
        has_more = len(rows) > limit
        items = [dict(row) for row in rows[:limit]]
        next_cursor = (
            self._encode_cursor(items[-1]["updated_at"], items[-1]["id"])
            if has_more and items else None
        )
        return {"items": items, "next_cursor": next_cursor}

    def list_memories(
        self, status: str | None = None, limit: int = 50, *,
        workspace_id: str | None = None, principal_id: str | None = None,
    ) -> list[dict]:
        return self.list_memories_page(
            status=status, limit=limit, workspace_id=workspace_id,
            principal_id=principal_id,
        )["items"]

    def set_archived(
        self, memory_id: str, archived: bool, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        occurred_at = datetime.now(UTC).isoformat()
        target = "archived" if archived else "active"
        with self._connect() as connection:
            row = connection.execute(
                """SELECT item.status FROM memory_items AS item
                   WHERE item.id = ? AND item.workspace_id = ?
                     AND EXISTS (
                         SELECT 1 FROM resource_authorship AS authorship
                         WHERE authorship.resource_type = 'memory_items'
                           AND authorship.resource_id = item.id
                           AND authorship.workspace_id = item.workspace_id
                           AND (
                               authorship.visibility = 'workspace'
                               OR authorship.actor_id = ?
                               OR (authorship.actor_kind = 'system' AND ? = ?)
                           )
                     )""",
                (
                    memory_id, workspace_id, actor_id, actor_id,
                    OWNER_PRINCIPAL_ID,
                ),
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

    def list_events(
        self, proposal_id: str | None = None, memory_id: str | None = None, *,
        workspace_id: str | None = None, principal_id: str | None = None,
    ) -> list[dict]:
        if proposal_id is not None and memory_id is not None:
            raise ValueError("Filter by proposal or memory, not both")
        if workspace_id is None or principal_id is None:
            return []
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_authorship'"
            ).fetchone() is None:
                return []
            clauses = [
                "event.workspace_id = ?",
                """EXISTS (
                    SELECT 1 FROM resource_authorship AS authorship
                    WHERE authorship.resource_type = 'memory_events'
                      AND authorship.resource_id = event.id
                      AND authorship.workspace_id = event.workspace_id
                      AND (
                          authorship.visibility = 'workspace'
                          OR (
                              authorship.visibility = 'personal_private'
                              AND (authorship.actor_id = ? OR (authorship.actor_kind = 'system' AND ? = ?))
                          )
                      )
                )""",
                """(
                    (event.proposal_id IS NOT NULL AND EXISTS (
                        SELECT 1 FROM memory_proposals AS proposal
                        WHERE proposal.id = event.proposal_id
                          AND proposal.workspace_id = event.workspace_id
                    ))
                    OR
                    (event.memory_id IS NOT NULL AND EXISTS (
                        SELECT 1 FROM memory_items AS item
                        JOIN memory_proposals AS proposal
                          ON proposal.id = item.proposal_id
                         AND proposal.workspace_id = item.workspace_id
                        WHERE item.id = event.memory_id
                          AND item.workspace_id = event.workspace_id
                    ))
                )""",
            ]
            params: list[object] = [workspace_id, principal_id, principal_id, OWNER_PRINCIPAL_ID]
            if proposal_id is not None:
                clauses.append("event.proposal_id = ?")
                params.append(proposal_id)
            elif memory_id is not None:
                clauses.append("event.memory_id = ?")
                params.append(memory_id)
            rows = connection.execute(
                "SELECT event.* FROM memory_events AS event WHERE "
                + " AND ".join(clauses)
                + (
                    " ORDER BY event.occurred_at, event.id"
                    if proposal_id is not None or memory_id is not None
                    else " ORDER BY event.occurred_at DESC, event.id DESC LIMIT 100"
                ),
                params,
            ).fetchall()
        return [dict(row) for row in rows]
