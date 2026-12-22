"""Constrained local agent runtime with explicit capability allowlists."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from humanity_os.documents import DocumentStore
from humanity_os.memory import MemoryStore
from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
)
from humanity_os.store import KnowledgeStore
from humanity_os.workspaces import WorkspaceAccessDenied, WorkspaceAuthorizer


class SearchToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=10, ge=1, le=10)


class ContextToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=200)
    passage_limit: int = Field(default=5, ge=1, le=10)
    max_context_chars: int = Field(default=4_000, ge=512, le=8_000)


class MemoryProposalToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10_000)
    rationale: str = Field(min_length=1, max_length=2_000)
    source_document_id: str | None = Field(default=None, max_length=128)
    source_chunk_id: str | None = Field(default=None, max_length=128)


AGENT_PROFILES = {
    "researcher": {
        "id": "researcher",
        "name": "Local Researcher",
        "description": "Searches owner knowledge and source documents; does not write durable memory.",
        "tools": ["knowledge.search", "documents.search", "documents.context"],
    },
    "curator": {
        "id": "curator",
        "name": "Memory Curator",
        "description": "Reviews source material and may create pending memory proposals only.",
        "tools": ["documents.search", "documents.context", "memory.propose"],
    },
}


TOOL_CATALOG = {
    "knowledge.search": {
        "description": "Search local owner knowledge records.",
        "risk": "read_only",
        "side_effects": False,
        "requires_separate_approval": False,
    },
    "documents.search": {
        "description": "Search local text and Markdown source chunks.",
        "risk": "read_only",
        "side_effects": False,
        "requires_separate_approval": False,
    },
    "documents.context": {
        "description": "Prepare a bounded source-cited local context packet.",
        "risk": "read_only",
        "side_effects": False,
        "requires_separate_approval": False,
    },
    "memory.propose": {
        "description": "Create a pending memory proposal; cannot approve or activate it.",
        "risk": "pending_owner_review",
        "side_effects": True,
        "requires_separate_approval": True,
    },
}


class _DefaultWorkspaceScope:
    """Sentinel distinguishing an omitted workspace from an explicit null scope."""


_DEFAULT_WORKSPACE_SCOPE = _DefaultWorkspaceScope()


class AgentRunLeaseLost(RuntimeError):
    """Raised when a worker no longer owns a live agent run lease."""


class AgentRuntimeStore:
    """Persist minimal run metadata and append-only invocation events."""

    def __init__(
        self,
        database_path: str | Path,
        *,
        worker_id: str | None = None,
        lease_duration_seconds: float = 60,
    ) -> None:
        if isinstance(lease_duration_seconds, bool):
            raise ValueError("Agent run lease duration must be a finite positive number")  # noqa: TRY004
        try:
            lease_duration = float(lease_duration_seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                "Agent run lease duration must be a finite positive number"
            ) from exc
        if not math.isfinite(lease_duration) or lease_duration <= 0:
            raise ValueError("Agent run lease duration must be a finite positive number")
        self.database_path = str(database_path)
        self._process_id = os.getpid()
        self.worker_id = worker_id or str(uuid4())
        self.lease_duration_seconds = lease_duration
        self.heartbeat_interval_seconds = max(0.01, self.lease_duration_seconds / 3)
        with self._connect() as connection:
            # Serialize first-start and legacy-schema migration across workers.
            # Without a write lock, two processes can both observe missing
            # columns and race the same ALTER TABLE statements.
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_runs (
                    id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('running', 'completed', 'failed')),
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    input_digest TEXT NOT NULL,
                    result_digest TEXT,
                    error_code TEXT,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                    worker_id TEXT,
                    lease_expires_at TEXT
                )"""
            )
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(agent_runs)")
            }
            if "worker_id" not in columns:
                connection.execute("ALTER TABLE agent_runs ADD COLUMN worker_id TEXT")
            if "lease_expires_at" not in columns:
                connection.execute("ALTER TABLE agent_runs ADD COLUMN lease_expires_at TEXT")
            if "workspace_id" not in columns:
                connection.execute(
                    "ALTER TABLE agent_runs ADD COLUMN workspace_id TEXT "
                    "NOT NULL DEFAULT 'workspace:local-owner'"
                )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_events (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL REFERENCES agent_runs(id),
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    details TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            event_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(agent_events)")
            }
            if "workspace_id" not in event_columns:
                connection.execute(
                    "ALTER TABLE agent_events ADD COLUMN workspace_id TEXT "
                    "NOT NULL DEFAULT 'workspace:local-owner'"
                )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS agent_events_no_update
                   BEFORE UPDATE ON agent_events
                   BEGIN SELECT RAISE(ABORT, 'agent events are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS agent_events_no_delete
                   BEFORE DELETE ON agent_events
                   BEGIN SELECT RAISE(ABORT, 'agent events are append-only'); END"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_runs_started "
                "ON agent_runs(started_at DESC, id DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_runs_lease "
                "ON agent_runs(status, lease_expires_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_events_run "
                "ON agent_events(run_id, occurred_at, id)"
            )
        # During application startup the coordinated authorship migration runs
        # after all stores have created their tables. Do not recover rows before
        # that registry exists: recovery itself appends an attributed audit event.
        with self._connect() as connection:
            authorship_registry_ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'resource_authorship'"
            ).fetchone() is not None
        if authorship_registry_ready:
            self.recover_expired_runs()

    def _connect(self) -> sqlite3.Connection:
        current_process_id = os.getpid()
        if current_process_id != self._process_id:
            # A preloaded application may be forked after store construction.
            # Never let parent and child processes share a lease ownership token.
            self._process_id = current_process_id
            self.worker_id = str(uuid4())
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _authorship_registry_ready(connection: sqlite3.Connection) -> bool:
        return connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' "
            "AND name = 'resource_authorship'"
        ).fetchone() is not None

    @staticmethod
    def _timestamp(value: datetime | None = None) -> datetime:
        result = value or datetime.now(UTC)
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError("Agent run timestamps must include a timezone")
        return result.astimezone(UTC)

    @staticmethod
    def _append_event(
        connection: sqlite3.Connection,
        run_id: str,
        event_type: str,
        occurred_at: str,
        details: dict,
        *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_kind: str = "system",
        actor_id: str | None = None,
        visibility: str = "personal_private",
    ) -> None:
        event_id = str(uuid4())
        connection.execute(
            """INSERT INTO agent_events(
                   id, run_id, event_type, occurred_at, details, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (
                event_id,
                run_id,
                event_type,
                occurred_at,
                json.dumps(details, ensure_ascii=False, sort_keys=True),
                workspace_id,
            ),
        )
        if not record_resource_authorship(
            connection, resource_type="agent_events", resource_id=event_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
            visibility=visibility, created_at=occurred_at,
        ):
            raise RuntimeError("Agent event authorship registry is required for writes")

    def start_run(
        self,
        agent_id: str,
        tool_name: str,
        input_digest: str,
        *,
        now: datetime | None = None,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> str:
        if workspace_id is None:
            raise ValueError("Agent run workspace scope is required")
        started = self._timestamp(now)
        self.recover_expired_runs(now=started, workspace_id=workspace_id)
        started_at = started.isoformat()
        lease_expires_at = (
            started + timedelta(seconds=self.lease_duration_seconds)
        ).isoformat()
        run_id = str(uuid4())
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO agent_runs(
                    id, agent_id, tool_name, status, started_at, input_digest,
                    workspace_id, worker_id, lease_expires_at
                ) VALUES (?, ?, ?, 'running', ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    agent_id,
                    tool_name,
                    started_at,
                    input_digest,
                    workspace_id,
                    self.worker_id,
                    lease_expires_at,
                ),
            )
            self._append_event(
                connection,
                run_id,
                "tool_invocation_started",
                started_at,
                {"agent_id": agent_id, "tool_name": tool_name},
                workspace_id=workspace_id,
                actor_kind="human" if principal_id is not None else "system",
                actor_id=principal_id,
                visibility="personal_private" if principal_id is not None else "workspace",
            )
            if not record_resource_authorship(
                connection, resource_type="agent_runs", resource_id=run_id,
                workspace_id=workspace_id,
                actor_kind="human" if principal_id is not None else "system",
                actor_id=principal_id,
                visibility="personal_private" if principal_id is not None else "workspace",
                created_at=started_at,
            ):
                raise RuntimeError("Agent run authorship registry is required for writes")
        return run_id

    def renew_run_lease(
        self,
        run_id: str,
        *,
        now: datetime | None = None,
        workspace_id: str = OWNER_WORKSPACE_ID,
    ) -> None:
        renewed_at = self._timestamp(now)
        timestamp = renewed_at.isoformat()
        lease_expires_at = (
            renewed_at + timedelta(seconds=self.lease_duration_seconds)
        ).isoformat()
        with self._connect() as connection:
            run = connection.execute(
                "SELECT 1 FROM agent_runs WHERE id = ? AND workspace_id = ?",
                (run_id, workspace_id),
            ).fetchone()
            if run is None:
                raise AgentRunLeaseLost("Agent run lease is unavailable in this workspace")
            authorship = connection.execute(
                """SELECT 1 FROM resource_authorship
                   WHERE resource_type = 'agent_runs'
                     AND resource_id = ? AND workspace_id = ?""",
                (run_id, workspace_id),
            ).fetchone()
            if authorship is None:
                raise RuntimeError("Agent run authorship is required for lease renewal")
            cursor = connection.execute(
                """UPDATE agent_runs SET lease_expires_at = ?
                   WHERE id = ? AND status = 'running' AND worker_id = ?
                   AND lease_expires_at > ? AND workspace_id = ?""",
                (lease_expires_at, run_id, self.worker_id, timestamp, workspace_id),
            )
            if cursor.rowcount != 1:
                raise AgentRunLeaseLost(
                    "Agent run lease is expired or owned by another worker"
                )

    @contextmanager
    def owned_lease_transaction(
        self, run_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID
    ):
        """Hold SQLite's write lock while committing a side effect for a live lease.

        The lease is renewed inside the same transaction before the caller's
        side effect. Recovery and competing workers cannot pass this write lock
        until the side effect commits or rolls back.
        """
        renewed_at = self._timestamp()
        timestamp = renewed_at.isoformat()
        lease_expires_at = (
            renewed_at + timedelta(seconds=self.lease_duration_seconds)
        ).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute(
                "SELECT 1 FROM agent_runs WHERE id = ? AND workspace_id = ?",
                (run_id, workspace_id),
            ).fetchone()
            if run is None:
                raise AgentRunLeaseLost("Agent run lease is unavailable in this workspace")
            authorship = connection.execute(
                """SELECT 1 FROM resource_authorship
                   WHERE resource_type = 'agent_runs'
                     AND resource_id = ? AND workspace_id = ?""",
                (run_id, workspace_id),
            ).fetchone()
            if authorship is None:
                raise RuntimeError("Agent run authorship is required for lease transaction")
            cursor = connection.execute(
                """UPDATE agent_runs SET lease_expires_at = ?
                   WHERE id = ? AND status = 'running' AND worker_id = ?
                   AND lease_expires_at > ? AND workspace_id = ?""",
                (lease_expires_at, run_id, self.worker_id, timestamp, workspace_id),
            )
            if cursor.rowcount != 1:
                raise AgentRunLeaseLost(
                    "Agent run lease is expired or owned by another worker"
                )
            yield connection

    def recover_expired_runs(
        self,
        *,
        now: datetime | None = None,
        workspace_id: str | None | _DefaultWorkspaceScope = _DEFAULT_WORKSPACE_SCOPE,
    ) -> int:
        # An explicit null scope must never become an unscoped recovery operation.
        if workspace_id is None:
            return 0
        if isinstance(workspace_id, _DefaultWorkspaceScope):
            workspace_id = OWNER_WORKSPACE_ID
        recovered_at = self._timestamp(now).isoformat()
        recovered = 0
        scope_clause = " AND workspace_id = ?" if workspace_id is not None else ""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # Recovery must not silently strand expired runs whose provenance
            # row is missing or mismatched. Without the original actor metadata,
            # a lifecycle event cannot be attributed safely, so abort the whole
            # recovery transaction before changing any run state.
            missing_authorship = connection.execute(
                """SELECT runs.id
                   FROM agent_runs AS runs
                   LEFT JOIN resource_authorship AS authorship
                     ON authorship.resource_type = 'agent_runs'
                    AND authorship.resource_id = runs.id
                    AND authorship.workspace_id = runs.workspace_id
                   WHERE runs.status = 'running'
                     AND (runs.lease_expires_at IS NULL OR runs.lease_expires_at <= ?)"""
                + scope_clause.replace("workspace_id", "runs.workspace_id")
                + " AND authorship.resource_id IS NULL LIMIT 1",
                (recovered_at, workspace_id) if workspace_id is not None else (recovered_at,),
            ).fetchone()
            if missing_authorship is not None:
                raise RuntimeError(
                    "Expired agent run is missing matching authorship metadata"
                )
            candidates = connection.execute(
                """SELECT runs.id, runs.workspace_id,
                          authorship.actor_kind, authorship.actor_id,
                          authorship.visibility
                   FROM agent_runs AS runs
                   JOIN resource_authorship AS authorship
                     ON authorship.resource_type = 'agent_runs'
                    AND authorship.resource_id = runs.id
                    AND authorship.workspace_id = runs.workspace_id
                   WHERE runs.status = 'running'
                   AND (runs.lease_expires_at IS NULL OR runs.lease_expires_at <= ?)"""
                + scope_clause.replace("workspace_id", "runs.workspace_id")
                + " ORDER BY runs.started_at, runs.id",
                (recovered_at, workspace_id) if workspace_id is not None else (recovered_at,),
            ).fetchall()
            for row in candidates:
                cursor = connection.execute(
                    """UPDATE agent_runs SET status = 'failed', finished_at = ?,
                       error_code = 'interrupted'
                       WHERE id = ? AND status = 'running'
                       AND (lease_expires_at IS NULL OR lease_expires_at <= ?)"""
                    + scope_clause,
                    (recovered_at, row["id"], recovered_at, workspace_id)
                    if workspace_id is not None
                    else (recovered_at, row["id"], recovered_at),
                )
                if cursor.rowcount != 1:
                    continue
                self._append_event(
                    connection,
                    row["id"],
                    "tool_invocation_failed",
                    recovered_at,
                    {"status": "failed", "error_code": "interrupted"},
                    workspace_id=row["workspace_id"],
                    actor_kind=row["actor_kind"],
                    actor_id=row["actor_id"],
                    visibility=row["visibility"],
                )
                recovered += 1
        return recovered

    def finish_run(
        self,
        run_id: str,
        *,
        result_digest: str | None = None,
        error_code: str | None = None,
        now: datetime | None = None,
        connection: sqlite3.Connection | None = None,
        workspace_id: str = OWNER_WORKSPACE_ID,
    ) -> None:
        if connection is not None:
            self._finish_run(
                connection,
                run_id,
                result_digest=result_digest,
                error_code=error_code,
                now=now,
                workspace_id=workspace_id,
            )
            return
        with self._connect() as active_connection:
            self._finish_run(
                active_connection,
                run_id,
                result_digest=result_digest,
                error_code=error_code,
                now=now,
                workspace_id=workspace_id,
            )

    def _finish_run(
        self,
        connection: sqlite3.Connection,
        run_id: str,
        *,
        result_digest: str | None = None,
        error_code: str | None = None,
        now: datetime | None = None,
        workspace_id: str = OWNER_WORKSPACE_ID,
    ) -> None:
        finished_at = self._timestamp(now).isoformat()
        status = "failed" if error_code else "completed"
        authorship = connection.execute(
            """SELECT actor_kind, actor_id, workspace_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'agent_runs' AND resource_id = ?""",
            (run_id,),
        ).fetchone()
        if authorship is None:
            raise RuntimeError("Agent run authorship is required for lifecycle events")
        if authorship["workspace_id"] != workspace_id:
            raise AgentRunLeaseLost("Agent run lease belongs to another workspace")
        cursor = connection.execute(
            """UPDATE agent_runs SET status = ?, finished_at = ?,
               result_digest = ?, error_code = ?
               WHERE id = ? AND status = 'running' AND worker_id = ?
               AND lease_expires_at > ? AND workspace_id = ?""",
            (
                status,
                finished_at,
                result_digest,
                error_code,
                run_id,
                self.worker_id,
                finished_at,
                workspace_id,
            ),
        )
        if cursor.rowcount != 1:
            row = connection.execute(
                "SELECT status, worker_id, lease_expires_at, error_code "
                "FROM agent_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Agent run is missing or already finished")
            if row["status"] != "running":
                if row["status"] == "failed" and row["error_code"] == "interrupted":
                    raise AgentRunLeaseLost(
                        "Agent run lease expired and the run was recovered"
                    )
                raise ValueError("Agent run is missing or already finished")
            raise AgentRunLeaseLost(
                "Agent run lease is expired or owned by another worker"
            )
        self._append_event(
            connection,
            run_id,
            "tool_invocation_failed" if error_code else "tool_invocation_completed",
            finished_at,
            {"status": status, "error_code": error_code},
            workspace_id=workspace_id,
            actor_kind=authorship["actor_kind"],
            actor_id=authorship["actor_id"],
            visibility=authorship["visibility"],
        )

    def list_runs(
        self, limit: int = 50, *, now: datetime | None = None,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if workspace_id is None:
            raise ValueError("Agent run reads require an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Agent run limit must be between 1 and 100")
        with self._connect() as connection:
            if not self._authorship_registry_ready(connection):
                return []
        self.recover_expired_runs(now=now, workspace_id=workspace_id)
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT runs.*
                   FROM agent_runs AS runs
                   JOIN resource_authorship AS authorship
                     ON authorship.resource_type = 'agent_runs'
                    AND authorship.resource_id = runs.id
                    AND authorship.workspace_id = runs.workspace_id
                   WHERE runs.workspace_id = ?
                     AND (
                         authorship.visibility != 'personal_private'
                         OR (
                             ? IS NOT NULL
                             AND authorship.actor_kind = 'human'
                             AND authorship.actor_id = ?
                         )
                     )
                   ORDER BY runs.started_at DESC, runs.id DESC
                   LIMIT ?""",
                (workspace_id, principal_id, principal_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_events(
        self, run_id: str | None = None, limit: int = 100, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if workspace_id is None:
            raise ValueError("Agent event reads require an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Agent event limit must be between 1 and 100")
        with self._connect() as connection:
            if not self._authorship_registry_ready(connection):
                return []
            clauses = [
                "events.workspace_id = ?",
                "event_authorship.workspace_id = events.workspace_id",
                "run_authorship.workspace_id = runs.workspace_id",
                """(
                    event_authorship.visibility != 'personal_private'
                    OR (
                        ? IS NOT NULL
                        AND event_authorship.actor_kind = 'human'
                        AND event_authorship.actor_id = ?
                    )
                )""",
                """(
                    run_authorship.visibility != 'personal_private'
                    OR (
                        ? IS NOT NULL
                        AND run_authorship.actor_kind = 'human'
                        AND run_authorship.actor_id = ?
                    )
                )""",
            ]
            params: list[object] = [
                workspace_id, principal_id, principal_id, principal_id, principal_id
            ]
            if run_id is not None:
                clauses.append("events.run_id = ?")
                params.append(run_id)
            sql = (
                "SELECT events.* FROM agent_events AS events "
                "JOIN agent_runs AS runs ON runs.id = events.run_id "
                "AND runs.workspace_id = events.workspace_id "
                "JOIN resource_authorship AS event_authorship "
                "ON event_authorship.resource_type = 'agent_events' "
                "AND event_authorship.resource_id = events.id "
                "JOIN resource_authorship AS run_authorship "
                "ON run_authorship.resource_type = 'agent_runs' "
                "AND run_authorship.resource_id = runs.id "
                "WHERE " + " AND ".join(clauses)
            )
            sql += (
                " ORDER BY events.occurred_at DESC, events.id DESC LIMIT ?"
                if run_id is None
                else " ORDER BY events.occurred_at, events.id LIMIT ?"
            )
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]


class AgentRuntime:
    """Invoke one allowlisted local tool per explicit owner request."""

    def __init__(
        self,
        database_path: str | Path,
        knowledge: KnowledgeStore,
        documents: DocumentStore,
        memory: MemoryStore,
    ) -> None:
        self.store = AgentRuntimeStore(database_path)
        self.knowledge = knowledge
        self.documents = documents
        self.memory = memory
        self.workspace_authorizer = WorkspaceAuthorizer(database_path)

    def _assert_workspace_access(
        self,
        principal_id: str | None,
        workspace_id: str,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        """Revalidate the initiating principal's current workspace membership."""
        if principal_id is None:
            return  # Explicit system-originated maintenance invocation.
        if connection is None:
            self.workspace_authorizer.resolve_workspace(principal_id, workspace_id)
            return
        principal = connection.execute(
            "SELECT 1 FROM principals WHERE id = ? AND status = 'active'",
            (principal_id,),
        ).fetchone()
        membership = connection.execute(
            """SELECT 1 FROM workspace_memberships AS m
               JOIN workspaces AS w ON w.id = m.workspace_id
               WHERE m.principal_id = ? AND m.workspace_id = ?
                 AND m.status = 'active'""",
            (principal_id, workspace_id),
        ).fetchone()
        if principal is None or membership is None:
            raise WorkspaceAccessDenied(
                "Principal has no active membership in the requested workspace"
            )

    @staticmethod
    def list_agents() -> list[dict]:
        return [dict(profile) for profile in AGENT_PROFILES.values()]

    @staticmethod
    def list_tools(agent_id: str | None = None) -> list[dict]:
        if agent_id is not None and agent_id not in AGENT_PROFILES:
            raise LookupError("Agent profile was not found")
        allowed = (
            set(AGENT_PROFILES[agent_id]["tools"])
            if agent_id is not None
            else set(TOOL_CATALOG)
        )
        return [
            {"name": name, **definition}
            for name, definition in TOOL_CATALOG.items()
            if name in allowed
        ]

    def invoke(
        self, agent_id: str, tool_name: str, arguments: dict, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        profile = AGENT_PROFILES.get(agent_id)
        if profile is None:
            raise LookupError("Agent profile was not found")
        if tool_name not in profile["tools"]:
            raise PermissionError("Tool is not granted to this agent profile")
        if not isinstance(arguments, dict):
            raise TypeError("Tool arguments must be an object")
        self._assert_workspace_access(principal_id, workspace_id)
        input_bytes = json.dumps(
            arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if len(input_bytes) > 20_000:
            raise ValueError("Agent tool arguments exceed the 20,000-byte limit")
        input_digest = hashlib.sha256(input_bytes).hexdigest()
        if workspace_id == OWNER_WORKSPACE_ID and principal_id == OWNER_PRINCIPAL_ID:
            # Preserve the narrow legacy library call shape for local callers and
            # test doubles; the default arguments still scope to the owner workspace.
            run_id = self.store.start_run(agent_id, tool_name, input_digest)
        else:
            run_id = self.store.start_run(
                agent_id,
                tool_name,
                input_digest,
                workspace_id=workspace_id,
                principal_id=principal_id,
            )

        heartbeat_stop = threading.Event()
        heartbeat_lost = threading.Event()

        def renew_lease() -> None:
            while not heartbeat_stop.wait(self.store.heartbeat_interval_seconds):
                try:
                    self.store.renew_run_lease(run_id, workspace_id=workspace_id)
                except (AgentRunLeaseLost, sqlite3.Error):
                    heartbeat_lost.set()
                    return

        heartbeat = threading.Thread(
            target=renew_lease,
            name=f"humanity-agent-lease-{run_id[:8]}",
            daemon=True,
        )
        heartbeat.start()

        def stop_heartbeat() -> None:
            heartbeat_stop.set()
            heartbeat.join()

        run_finished = False
        try:
            if tool_name == "knowledge.search":
                payload = SearchToolInput.model_validate(arguments)
                records = self.knowledge.list(
                    limit=payload.limit,
                    query=payload.query,
                    workspace_id=workspace_id,
                    principal_id=principal_id,
                )
                result = [
                    {
                        "id": record.id,
                        "kind": record.kind,
                        "title": record.title,
                        "visibility": record.visibility,
                        "updated_at": record.updated_at.isoformat(),
                        "excerpt": record.content[:500],
                    }
                    for record in records
                ]
            elif tool_name == "documents.search":
                payload = SearchToolInput.model_validate(arguments)
                result = self.documents.search(
                    payload.query,
                    limit=payload.limit,
                    workspace_id=workspace_id,
                    principal_id=principal_id,
                )
            elif tool_name == "documents.context":
                payload = ContextToolInput.model_validate(arguments)
                result = self.documents.prepare_context(
                    payload.query,
                    passage_limit=payload.passage_limit,
                    max_context_chars=payload.max_context_chars,
                    workspace_id=workspace_id,
                    principal_id=principal_id,
                )
            elif tool_name == "memory.propose":
                payload = MemoryProposalToolInput.model_validate(arguments)
                stop_heartbeat()
                if heartbeat_lost.is_set():
                    raise AgentRunLeaseLost(
                        "Agent run lease was lost before the memory proposal could be written"
                    )
                with self.store.owned_lease_transaction(
                    run_id, workspace_id=workspace_id
                ) as connection:
                    self._assert_workspace_access(
                        principal_id, workspace_id, connection=connection
                    )
                    proposal = self.memory.create_proposal(
                        **payload.model_dump(),
                        actor=agent_id,
                        connection=connection,
                        workspace_id=workspace_id,
                        actor_id=None,
                        actor_kind="system",
                    )
                    result = {
                        "proposal_id": proposal["id"],
                        "title": proposal["title"],
                        "status": proposal["status"],
                        "requires_owner_approval": True,
                    }
                    result_bytes = json.dumps(
                        result,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                        default=str,
                    ).encode("utf-8")
                    if len(result_bytes) > 20_000:
                        raise ValueError("Agent tool result exceeds the 20,000-byte limit")
                    result_digest = hashlib.sha256(result_bytes).hexdigest()
                    self.store.finish_run(
                        run_id,
                        result_digest=result_digest,
                        connection=connection,
                        workspace_id=workspace_id,
                    )
                run_finished = True
            else:
                raise PermissionError("Tool is not registered")
            result_bytes = json.dumps(
                result, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
            ).encode("utf-8")
            if len(result_bytes) > 20_000:
                raise ValueError("Agent tool result exceeds the 20,000-byte limit")
            result_digest = hashlib.sha256(result_bytes).hexdigest()
            stop_heartbeat()
            if heartbeat_lost.is_set():
                raise AgentRunLeaseLost(
                    "Agent run lease was lost before the tool result could be committed"
                )
            if not run_finished:
                with self.store.owned_lease_transaction(
                    run_id, workspace_id=workspace_id
                ) as connection:
                    self._assert_workspace_access(
                        principal_id, workspace_id, connection=connection
                    )
                    self.store.finish_run(
                        run_id,
                        result_digest=result_digest,
                        connection=connection,
                        workspace_id=workspace_id,
                    )
            return {
                "run_id": run_id,
                "agent_id": agent_id,
                "tool_name": tool_name,
                "result": result,
            }
        except AgentRunLeaseLost:
            stop_heartbeat()
            raise
        except Exception as exc:
            stop_heartbeat()
            try:
                self.store.finish_run(
                    run_id,
                    error_code=type(exc).__name__,
                    workspace_id=workspace_id,
                )
            except AgentRunLeaseLost as lease_error:
                raise lease_error from exc
            raise
        finally:
            stop_heartbeat()



__all__ = [
    "AGENT_PROFILES",
    "TOOL_CATALOG",
    "AgentRunLeaseLost",
    "AgentRuntime",
    "AgentRuntimeStore",
]
