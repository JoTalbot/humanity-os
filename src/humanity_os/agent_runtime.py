"""Constrained local agent runtime with explicit capability allowlists."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from humanity_os.documents import DocumentStore
from humanity_os.memory import MemoryStore
from humanity_os.schema import record_resource_authorship
from humanity_os.store import KnowledgeStore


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


class AgentRunLeaseLost(RuntimeError):
    """Raised when a worker no longer owns a live agent run lease."""


class AgentQuotaExceeded(RuntimeError):
    """Raised when a workspace reaches a durable Agent Runtime quota."""


class AgentRuntimeStore:
    """Persist minimal run metadata and append-only invocation events."""

    def __init__(
        self,
        database_path: str | Path,
        *,
        worker_id: str | None = None,
        lease_duration_seconds: float = 60,
        max_active_runs_per_workspace: int = 4,
        max_runs_per_workspace_per_utc_day: int = 100,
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
        for name, value in (
            ("max_active_runs_per_workspace", max_active_runs_per_workspace),
            ("max_runs_per_workspace_per_utc_day", max_runs_per_workspace_per_utc_day),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self.lease_duration_seconds = lease_duration
        self.max_active_runs_per_workspace = max_active_runs_per_workspace
        self.max_runs_per_workspace_per_utc_day = max_runs_per_workspace_per_utc_day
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
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_tool_idempotency (
                    workspace_id TEXT NOT NULL,
                    principal_scope TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_digest TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    result_digest TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (
                        workspace_id, principal_scope, agent_id, tool_name, idempotency_key
                    )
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
        # Recovery requires an explicit workspace and therefore belongs to
        # scoped operations (start_run/list_runs), never global construction.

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
        workspace_id: str,
        actor_kind: str,
        actor_id: str | None,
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
        record_resource_authorship(
            connection, resource_type="agent_events", resource_id=event_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
            created_at=occurred_at,
        )

    def _validate_principal_scope(
        self, connection: sqlite3.Connection, principal_id: str | None
    ) -> None:
        """Validate a human actor using the caller's database transaction."""
        if principal_id is None:
            return
        principals_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'principals'"
        ).fetchone()
        if principals_table is None:
            # Preserve standalone legacy-store use before identity migrations exist.
            return
        principal = connection.execute(
            "SELECT kind, status FROM principals WHERE id = ?",
            (principal_id,),
        ).fetchone()
        if principal is None or principal["kind"] != "human" or principal["status"] != "active":
            raise ValueError("Agent run principal must identify an active human principal")
        lifecycle_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' "
            "AND name = 'principal_lifecycle'"
        ).fetchone()
        if lifecycle_table is not None:
            lifecycle = connection.execute(
                "SELECT status FROM principal_lifecycle WHERE principal_id = ?",
                (principal_id,),
            ).fetchone()
            if lifecycle is None or lifecycle["status"] != "active":
                raise ValueError("Agent run principal must have an active lifecycle")

    def start_run(
        self,
        agent_id: str,
        tool_name: str,
        input_digest: str,
        *,
        now: datetime | None = None,
        workspace_id: str,
        principal_id: str | None,
    ) -> str:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent run workspace scope is required")
        if principal_id is not None and (
            not isinstance(principal_id, str) or not principal_id.strip()
        ):
            raise ValueError("Agent run principal scope must be a non-empty identifier")
        # Preflight before recovery so an invalid actor cannot mutate unrelated runs.
        with self._connect() as connection:
            self._validate_principal_scope(connection, principal_id)
        self.recover_expired_runs(now=now, workspace_id=workspace_id)
        run_id = str(uuid4())
        with self._connect() as connection:
            # Acquire the write lock before sampling lease time. A lock wait must
            # not consume the new run's lease before it is even created.
            connection.execute("BEGIN IMMEDIATE")
            started = self._timestamp(now)
            started_at = started.isoformat()
            lease_expires_at = (
                started + timedelta(seconds=self.lease_duration_seconds)
            ).isoformat()
            # Serialize lifecycle revalidation, quota checks, and run creation
            # against concurrent workers. A rejected invocation creates no run.
            self._validate_principal_scope(connection, principal_id)
            active_count = connection.execute(
                """SELECT COUNT(*) FROM agent_runs
                   WHERE workspace_id = ? AND status = 'running'
                   AND lease_expires_at > ?""",
                (workspace_id, started_at),
            ).fetchone()[0]
            if active_count >= self.max_active_runs_per_workspace:
                raise AgentQuotaExceeded(
                    "Workspace has reached its concurrent agent invocation limit"
                )
            day_start = started.replace(hour=0, minute=0, second=0, microsecond=0)
            next_day = day_start + timedelta(days=1)
            daily_count = connection.execute(
                """SELECT COUNT(*) FROM agent_runs
                   WHERE workspace_id = ? AND started_at >= ? AND started_at < ?""",
                (workspace_id, day_start.isoformat(), next_day.isoformat()),
            ).fetchone()[0]
            if daily_count >= self.max_runs_per_workspace_per_utc_day:
                raise AgentQuotaExceeded(
                    "Workspace has reached its daily agent invocation limit"
                )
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
            )
            record_resource_authorship(
                connection, resource_type="agent_runs", resource_id=run_id,
                workspace_id=workspace_id,
                actor_kind="human" if principal_id is not None else "system",
                actor_id=principal_id,
                created_at=started_at,
            )
        return run_id

    def renew_run_lease(
        self, run_id: str, *, workspace_id: str, now: datetime | None = None
    ) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent run lease workspace scope is required")
        with self._connect() as connection:
            # Sample the clock only after SQLite grants the write lock. Otherwise
            # a long lock wait could make an already-expired lease look live.
            connection.execute("BEGIN IMMEDIATE")
            renewed_at = self._timestamp(now)
            timestamp = renewed_at.isoformat()
            lease_expires_at = (
                renewed_at + timedelta(seconds=self.lease_duration_seconds)
            ).isoformat()
            cursor = connection.execute(
                """UPDATE agent_runs SET lease_expires_at = ?
                   WHERE id = ? AND workspace_id = ? AND status = 'running'
                   AND worker_id = ? AND lease_expires_at > ?""",
                (lease_expires_at, run_id, workspace_id, self.worker_id, timestamp),
            )
            if cursor.rowcount != 1:
                raise AgentRunLeaseLost(
                    "Agent run lease is expired or owned by another worker"
                )

    @contextmanager
    def owned_lease_transaction(self, run_id: str, *, workspace_id: str):
        """Hold SQLite's write lock while committing a side effect for a live lease.

        The lease is renewed inside the same transaction before the caller's
        side effect. Recovery and competing workers cannot pass this write lock
        until the side effect commits or rolls back.
        """
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent run lease workspace scope is required")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # The timestamp must follow lock acquisition, not precede a possible
            # SQLite busy-timeout wait.
            renewed_at = self._timestamp()
            timestamp = renewed_at.isoformat()
            lease_expires_at = (
                renewed_at + timedelta(seconds=self.lease_duration_seconds)
            ).isoformat()
            cursor = connection.execute(
                """UPDATE agent_runs SET lease_expires_at = ?
                   WHERE id = ? AND workspace_id = ? AND status = 'running'
                   AND worker_id = ? AND lease_expires_at > ?""",
                (lease_expires_at, run_id, workspace_id, self.worker_id, timestamp),
            )
            if cursor.rowcount != 1:
                raise AgentRunLeaseLost(
                    "Agent run lease is expired or owned by another worker"
                )
            yield connection

    def recover_expired_runs(
        self, *, workspace_id: str, now: datetime | None = None
    ) -> int:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent run recovery requires an explicit workspace scope")
        recovered = 0
        query = """SELECT id, workspace_id FROM agent_runs
                   WHERE status = 'running'
                   AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                   AND workspace_id = ?
                   ORDER BY started_at, id"""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # Evaluate expiry against the time at which this worker actually
            # acquired the write lock.
            recovered_at = self._timestamp(now).isoformat()
            parameters = [recovered_at, workspace_id]
            candidates = connection.execute(query, parameters).fetchall()
            for row in candidates:
                cursor = connection.execute(
                    """UPDATE agent_runs SET status = 'failed', finished_at = ?,
                       error_code = 'interrupted'
                       WHERE id = ? AND workspace_id = ? AND status = 'running'
                       AND (lease_expires_at IS NULL OR lease_expires_at <= ?)""",
                    (recovered_at, row["id"], row["workspace_id"], recovered_at),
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
                    actor_kind="system",
                    actor_id=None,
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
        workspace_id: str,
    ) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent run completion workspace scope is required")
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
        workspace_id: str,
    ) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent run completion workspace scope is required")
        # A standalone completion must serialize against recovery and lease
        # renewal before it samples the expiry clock. Callers already holding an
        # explicit write transaction (for example memory.propose) keep that lock.
        if not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
        finished_at = self._timestamp(now).isoformat()
        status = "failed" if error_code else "completed"
        cursor = connection.execute(
            """UPDATE agent_runs SET status = ?, finished_at = ?,
               result_digest = ?, error_code = ?
               WHERE id = ? AND workspace_id = ? AND status = 'running'
               AND worker_id = ? AND lease_expires_at > ?""",
            (
                status,
                finished_at,
                result_digest,
                error_code,
                run_id,
                workspace_id,
                self.worker_id,
                finished_at,
            ),
        )
        if cursor.rowcount != 1:
            row = connection.execute(
                "SELECT status, worker_id, lease_expires_at, error_code "
                "FROM agent_runs WHERE id = ? AND workspace_id = ?",
                (run_id, workspace_id),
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
            actor_kind="system",
            actor_id=None,
        )

    def list_runs(
        self, limit: int = 50, *, now: datetime | None = None,
        workspace_id: str,
    ) -> list[dict]:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent run listing requires an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Agent run limit must be between 1 and 100")
        self.recover_expired_runs(now=now, workspace_id=workspace_id)
        sql = "SELECT * FROM agent_runs WHERE workspace_id = ?"
        params: list[object] = [workspace_id]
        sql += " ORDER BY started_at DESC, id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def list_events(
        self, run_id: str | None = None, limit: int = 100, *,
        workspace_id: str,
    ) -> list[dict]:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Agent event listing requires an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Agent event limit must be between 1 and 100")
        clauses: list[str] = ["workspace_id = ?"]
        params: list[object] = [workspace_id]
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        sql = "SELECT * FROM agent_events"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY occurred_at DESC, id DESC LIMIT ?" if run_id is None else " ORDER BY occurred_at, id LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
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
        *,
        max_active_runs_per_workspace: int = 4,
        max_runs_per_workspace_per_utc_day: int = 100,
    ) -> None:
        self.store = AgentRuntimeStore(
            database_path,
            max_active_runs_per_workspace=max_active_runs_per_workspace,
            max_runs_per_workspace_per_utc_day=max_runs_per_workspace_per_utc_day,
        )
        self.knowledge = knowledge
        self.documents = documents
        self.memory = memory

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
        workspace_id: str,
        principal_id: str | None,
        authorization_check: Callable[[], None],
        idempotency_key: str | None = None,
    ) -> dict:
        profile = AGENT_PROFILES.get(agent_id)
        if profile is None:
            raise LookupError("Agent profile was not found")
        if tool_name not in profile["tools"]:
            raise PermissionError("Tool is not granted to this agent profile")
        if not isinstance(arguments, dict):
            raise TypeError("Tool arguments must be an object")
        input_bytes = json.dumps(
            arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if len(input_bytes) > 20_000:
            raise ValueError("Agent tool arguments exceed the 20,000-byte limit")
        if tool_name == "memory.propose":
            if not isinstance(idempotency_key, str) or not idempotency_key.strip():
                raise ValueError("memory.propose requires an idempotency key")
            if len(idempotency_key) > 128 or not idempotency_key.isprintable():
                raise ValueError("Agent idempotency key must contain 1-128 printable characters")
        input_digest = hashlib.sha256(input_bytes).hexdigest()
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
            # Re-check the caller's current workspace grant immediately before
            # executing a tool; the request middleware check may now be stale.
            authorization_check()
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
                    payload.query, limit=payload.limit, workspace_id=workspace_id
                )
            elif tool_name == "documents.context":
                payload = ContextToolInput.model_validate(arguments)
                result = self.documents.prepare_context(
                    payload.query,
                    passage_limit=payload.passage_limit,
                    max_context_chars=payload.max_context_chars,
                    workspace_id=workspace_id,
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
                    # The write lock serializes authorization and concurrent retries.
                    authorization_check()
                    principal_scope = (
                        f"principal:{principal_id}" if principal_id is not None else "system"
                    )
                    existing = connection.execute(
                        """SELECT request_digest, response_json, result_digest
                           FROM agent_tool_idempotency
                           WHERE workspace_id = ? AND principal_scope = ?
                           AND agent_id = ? AND tool_name = ? AND idempotency_key = ?""",
                        (workspace_id, principal_scope, agent_id, tool_name, idempotency_key),
                    ).fetchone()
                    if existing is not None:
                        if existing["request_digest"] != input_digest:
                            raise ValueError(
                                "Idempotency key was already used with different arguments"
                            )
                        response = json.loads(existing["response_json"])
                        self.store.finish_run(
                            run_id, result_digest=existing["result_digest"],
                            connection=connection, workspace_id=workspace_id,
                        )
                        run_finished = True
                        return response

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
                        result, ensure_ascii=False, sort_keys=True,
                        separators=(",", ":"), default=str,
                    ).encode("utf-8")
                    if len(result_bytes) > 20_000:
                        raise ValueError("Agent tool result exceeds the 20,000-byte limit")
                    result_digest = hashlib.sha256(result_bytes).hexdigest()
                    response = {
                        "run_id": run_id, "agent_id": agent_id,
                        "tool_name": tool_name, "result": result,
                    }
                    connection.execute(
                        """INSERT INTO agent_tool_idempotency(
                               workspace_id, principal_scope, agent_id, tool_name,
                               idempotency_key, request_digest, run_id, response_json,
                               result_digest, created_at
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            workspace_id, principal_scope, agent_id, tool_name,
                            idempotency_key, input_digest, run_id,
                            json.dumps(response, ensure_ascii=False, sort_keys=True),
                            result_digest, self.store._timestamp().isoformat(),
                        ),
                    )
                    self.store.finish_run(
                        run_id, result_digest=result_digest,
                        connection=connection, workspace_id=workspace_id,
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
                self.store.finish_run(
                    run_id, result_digest=result_digest, workspace_id=workspace_id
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
    "AgentQuotaExceeded",
    "AgentRunLeaseLost",
    "AgentRuntime",
    "AgentRuntimeStore",
]
