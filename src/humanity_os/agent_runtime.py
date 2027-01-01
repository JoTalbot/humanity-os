"""Constrained local agent runtime with explicit capability allowlists."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
from contextlib import contextmanager, nullcontext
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

__all__ = [
    "AGENT_PROFILES",
    "TOOL_CATALOG",
    "AgentRunLeaseLost",
    "AgentRuntime",
    "AgentRuntimeStore",
]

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
                    initiating_principal_id TEXT,
                    worker_id TEXT,
                    lease_expires_at TEXT
                )"""
            )
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(agent_runs)")
            }
            if "initiating_principal_id" not in columns:
                connection.execute("ALTER TABLE agent_runs ADD COLUMN initiating_principal_id TEXT")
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
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                    initiating_principal_id TEXT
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
            if "initiating_principal_id" not in event_columns:
                connection.execute(
                    "ALTER TABLE agent_events ADD COLUMN initiating_principal_id TEXT"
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
        # Legacy rows without explicit workspace metadata use the owner-workspace
        # default. Startup recovery must not mutate active work in other workspaces.
        self.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID)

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

    def require_active_membership(
        self,
        workspace_id: str | None,
        principal_id: str | None,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        """Require a real active human membership, optionally in a write transaction.

        Reusing the caller's transaction closes the authorization/write race:
        revocation committed before the transaction begins must be observed
        before a durable agent side effect is accepted.
        """
        if not isinstance(workspace_id, str) or not workspace_id:
            raise PermissionError(
                "Agent invocation requires an active workspace membership"
            )
        if not isinstance(principal_id, str) or not principal_id:
            raise PermissionError(
                "Agent invocation requires an authenticated human principal"
            )
        active_connection = self._connect() if connection is None else nullcontext(connection)
        with active_connection as current:
            tables = {
                row["name"] for row in current.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if not {"principals", "workspace_memberships"} <= tables:
                raise PermissionError("Agent invocation requires workspace identity records")
            membership = current.execute(
                """SELECT 1
                   FROM principals AS principal
                   JOIN workspace_memberships AS membership
                     ON membership.principal_id = principal.id
                   WHERE principal.id = ? AND principal.kind = 'human'
                     AND principal.status = 'active'
                     AND membership.workspace_id = ?
                     AND membership.status = 'active'""",
                (principal_id, workspace_id),
            ).fetchone()
        if membership is None:
            raise PermissionError("Agent invocation requires an active workspace membership")

    @staticmethod
    def _require_event_authorship_registry(connection: sqlite3.Connection) -> None:
        """Reject damaged workspace identity history while preserving true legacy DBs."""
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        migration_rows = (
            connection.execute(
                "SELECT version, name, typeof(version) AS version_storage_class "
                "FROM schema_migrations"
            ).fetchall()
            if "schema_migrations" in tables else []
        )
        # SQLite's dynamic typing means INTEGER-affinity columns can still
        # contain REAL or BLOB values. Do not coerce a damaged migration
        # version with int(): e.g. 5.5 or b"5" must not impersonate v5.
        if any(row["version_storage_class"] != "integer" for row in migration_rows):
            raise PermissionError(
                "Agent Runtime events require integer resource authorship "
                "migration versions"
            )
        marker_rows = [row for row in migration_rows if row["version"] == 5]
        marker = marker_rows[0] if len(marker_rows) == 1 else None
        workspace_migration_reached = any(
            row["version"] >= 5 for row in migration_rows
        )

        # A surviving workspace identity primitive proves this is not a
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
                "Agent Runtime events require a valid resource authorship migration marker"
            )

        if not workspace_migration_reached:
            return

        if marker is None or marker["name"] != "resource_authorship_registry":
            raise PermissionError(
                "Agent Runtime events require a valid resource authorship migration marker"
            )

        registry = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        if registry is None:
            raise PermissionError(
                "Agent Runtime events require the resource authorship registry"
            )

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
        initiating_principal_id: str | None = None,
    ) -> None:
        AgentRuntimeStore._require_event_authorship_registry(connection)
        event_id = str(uuid4())
        connection.execute(
            """INSERT INTO agent_events(
                   id, run_id, event_type, occurred_at, details, workspace_id,
                   initiating_principal_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id,
                run_id,
                event_type,
                occurred_at,
                json.dumps(details, ensure_ascii=False, sort_keys=True),
                workspace_id,
                initiating_principal_id,
            ),
        )
        authorship_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        inherited = (
            connection.execute(
                """SELECT actor_kind, actor_id, visibility FROM resource_authorship
                   WHERE resource_type = 'agent_runs' AND resource_id = ?
                     AND workspace_id = ?""",
                (run_id, workspace_id),
            ).fetchone()
            if authorship_table is not None else None
        )
        if inherited is not None and actor_kind == "system" and actor_id is None:
            actor_kind = inherited["actor_kind"]
            actor_id = inherited["actor_id"]
            visibility = inherited["visibility"]
        else:
            # The start event is written before the run's authorship row. Give
            # it the same conservative default that the run will receive.
            visibility = "personal_private" if actor_kind == "human" else "workspace"
        record_resource_authorship(
            connection, resource_type="agent_events", resource_id=event_id,
            workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
            visibility=visibility, created_at=occurred_at,
        )

    def _require_run_initiator_membership(
        self,
        connection: sqlite3.Connection,
        workspace_id: str,
        principal_id: str | None,
    ) -> None:
        """Require human membership when workspace identity has been installed.

        Preserve the pre-workspace legacy store contract, but never let a
        service identity or stale membership bypass the tenant boundary once
        identity records exist.
        """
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
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if tables & identity_tables:
            self.require_active_membership(
                workspace_id, principal_id, connection=connection
            )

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
        # Check before request-triggered lease recovery, which itself writes
        # terminal run/event state. The write transaction below repeats the
        # check to close revocation races before this run is persisted.
        with self._connect() as authorization_connection:
            # Validate the identity migration boundary before membership checks,
            # so partial/damaged identity schemas fail closed with the primary
            # migration-integrity error rather than a misleading missing-record error.
            self._require_event_authorship_registry(authorization_connection)
            self._require_run_initiator_membership(
                authorization_connection, workspace_id, principal_id
            )
        started = self._timestamp(now)
        self.recover_expired_runs(now=started, workspace_id=workspace_id)
        started_at = started.isoformat()
        lease_expires_at = (
            started + timedelta(seconds=self.lease_duration_seconds)
        ).isoformat()
        run_id = str(uuid4())
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_event_authorship_registry(connection)
            self._require_run_initiator_membership(
                connection, workspace_id, principal_id
            )
            connection.execute(
                """INSERT INTO agent_runs(
                    id, agent_id, tool_name, status, started_at, input_digest,
                    workspace_id, initiating_principal_id, worker_id, lease_expires_at
                ) VALUES (?, ?, ?, 'running', ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    agent_id,
                    tool_name,
                    started_at,
                    input_digest,
                    workspace_id,
                    principal_id,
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
                initiating_principal_id=principal_id,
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
        self, run_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID,
        now: datetime | None = None
    ) -> None:
        renewed_at = self._timestamp(now)
        timestamp = renewed_at.isoformat()
        lease_expires_at = (
            renewed_at + timedelta(seconds=self.lease_duration_seconds)
        ).isoformat()
        with self._connect() as connection:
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
        self, *, now: datetime | None = None, workspace_id: str | None = None
    ) -> int:
        recovered_at = self._timestamp(now).isoformat()
        recovered = 0
        # A missing scope means the legacy owner workspace, never every tenant.
        workspace_id = OWNER_WORKSPACE_ID if workspace_id is None else workspace_id
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            candidates = connection.execute(
                """SELECT id, workspace_id, initiating_principal_id FROM agent_runs
                   WHERE status = 'running'
                   AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                   AND workspace_id = ?
                   ORDER BY started_at, id""",
                (recovered_at, workspace_id),
            ).fetchall()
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
                    initiating_principal_id=row["initiating_principal_id"],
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
                "SELECT status, worker_id, lease_expires_at, error_code, workspace_id "
                "FROM agent_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if row is None or row["workspace_id"] != workspace_id:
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
        run = connection.execute(
            "SELECT initiating_principal_id FROM agent_runs WHERE id = ?", (run_id,)
        ).fetchone()
        self._append_event(
            connection,
            run_id,
            "tool_invocation_failed" if error_code else "tool_invocation_completed",
            finished_at,
            {"status": status, "error_code": error_code},
            workspace_id=workspace_id,
            initiating_principal_id=run["initiating_principal_id"],
        )

    def _has_human_history_identity(
        self, connection: sqlite3.Connection, principal_id: str | None
    ) -> bool:
        """Allow history reads only for identified humans, not anonymous/service callers.

        Historical authorship remains readable by its human author after membership
        revocation; tenant and personal-private filters below still constrain rows.
        """
        if not isinstance(principal_id, str) or not principal_id:
            return False
        principal_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'principals'"
        ).fetchone()
        if principal_table is None:
            return principal_id == OWNER_PRINCIPAL_ID
        return connection.execute(
            "SELECT 1 FROM principals WHERE id = ? AND kind = 'human' AND status = 'active'",
            (principal_id,),
        ).fetchone() is not None

    @staticmethod
    def _restrict_history_without_membership(
        connection: sqlite3.Connection,
        sql: str,
        params: list[object],
        *,
        table_name: str,
        resource_type: str,
        workspace_id: str,
        principal_id: str,
    ) -> str:
        """Keep revoked/non-member humans on their own historical agent records.

        Active workspace members may see workspace-visible history. A human
        who no longer has active membership retains only records they authored;
        they must not inherit visibility of other members' workspace history.
        """
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if {"principals", "workspace_memberships"} <= tables:
            membership = connection.execute(
                """SELECT 1
                   FROM principals AS principal
                   JOIN workspace_memberships AS membership
                     ON membership.principal_id = principal.id
                   WHERE principal.id = ? AND principal.kind = 'human'
                     AND principal.status = 'active'
                     AND membership.workspace_id = ?
                     AND membership.status = 'active'""",
                (principal_id, workspace_id),
            ).fetchone()
            if membership is not None:
                return sql
        elif not tables.intersection({
            "principals", "workspaces", "workspace_memberships",
            "service_identities", "principal_credentials",
            "workspace_capability_grants", "workspace_invitations",
            "resource_authorship",
        }):
            # Preserve the pre-workspace owner-local store contract only for a
            # genuine legacy database with no workspace identity markers.
            if principal_id == OWNER_PRINCIPAL_ID and workspace_id == OWNER_WORKSPACE_ID:
                return sql
            return sql + " AND 0 = 1"

        predicate = f""" AND EXISTS (
            SELECT 1 FROM resource_authorship a
            WHERE a.resource_type = ?
              AND a.resource_id = {table_name}.id
              AND a.workspace_id = {table_name}.workspace_id
              AND a.actor_kind = 'human'
              AND a.actor_id = ?
        )"""
        if " ORDER BY " in sql:
            base, ordering = sql.split(" ORDER BY ", 1)
            sql = base + predicate + " ORDER BY " + ordering
        else:
            sql += predicate
        params.extend((resource_type, principal_id))
        return sql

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
        """Hide personal-private run/event records from non-authors."""
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        if exists is None:
            # Preserve legacy owner-local runtime databases, but never let a
            # missing authorship registry broaden anonymous/member visibility.
            if principal_id != OWNER_PRINCIPAL_ID:
                return sql + " AND 0 = 1"
            return sql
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

    def list_runs(
        self, limit: int = 50, *, now: datetime | None = None,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("Agent run limit must be between 1 and 100")
        if workspace_id is None:
            return []
        sql = """SELECT id, agent_id, tool_name, status, started_at, finished_at,
                 input_digest, result_digest, error_code, workspace_id, worker_id,
                 lease_expires_at FROM agent_runs"""
        params: list[object] = []
        sql += " WHERE workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            self._require_event_authorship_registry(connection)
            if not self._has_human_history_identity(connection, principal_id):
                return []
            sql = self._restrict_history_without_membership(
                connection, sql, params, table_name="agent_runs",
                resource_type="agent_runs", workspace_id=workspace_id,
                principal_id=principal_id,
            )
            sql = self._apply_private_scope(
                connection, sql, params, table_name="agent_runs",
                resource_type="agent_runs", principal_id=principal_id,
            )
            sql += " ORDER BY started_at DESC, id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def list_events(
        self, run_id: str | None = None, limit: int = 100, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("Agent event limit must be between 1 and 100")
        clauses: list[str] = []
        params: list[object] = []
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        if workspace_id is None:
            return []
        clauses.append("workspace_id = ?")
        params.append(workspace_id)
        sql = """SELECT id, run_id, event_type, occurred_at, details, workspace_id
                 FROM agent_events"""
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self._connect() as connection:
            self._require_event_authorship_registry(connection)
            if not self._has_human_history_identity(connection, principal_id):
                return []
            sql = self._restrict_history_without_membership(
                connection, sql, params, table_name="agent_events",
                resource_type="agent_events", workspace_id=workspace_id,
                principal_id=principal_id,
            )
            sql = self._apply_private_scope(
                connection, sql, params, table_name="agent_events",
                resource_type="agent_events", principal_id=principal_id,
            )
            sql += (
                " ORDER BY occurred_at DESC, id DESC LIMIT ?"
                if run_id is None else " ORDER BY occurred_at, id LIMIT ?"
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
        # The HTTP route checks session and workspace selection, but internal
        # service/tool callers must independently prove the same membership.
        self.store.require_active_membership(workspace_id, principal_id)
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
                    payload.query, limit=payload.limit, workspace_id=workspace_id,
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
                    self.store.require_active_membership(
                        workspace_id, principal_id, connection=connection
                    )
                    proposal = self.memory.create_proposal(
                        **payload.model_dump(),
                        actor=agent_id,
                        connection=connection,
                        workspace_id=workspace_id,
                        actor_id=None,
                        actor_kind="system",
                        principal_id=principal_id,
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
