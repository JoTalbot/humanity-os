"""Lease-fenced control state for approved Agent Runtime plans.

This module deliberately does not invoke tools. It provides durable step
coordination primitives for a future executor to integrate safely.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from humanity_os.agent_runtime import AGENT_PROFILES, TOOL_CATALOG
from humanity_os.schema import OWNER_PRINCIPAL_ID


class AgentPlanExecutionLeaseLost(RuntimeError):
    """Raised when a step lease is missing, expired, or no longer owned."""


class AgentPlanExecutionStore:
    """Persist sequential step control, human checkpoints, and cancellation."""

    def __init__(
        self, database_path: str | Path, *, lease_duration_seconds: float = 60
    ) -> None:
        if isinstance(lease_duration_seconds, bool):
            raise TypeError("Execution lease duration must be finite and positive")
        try:
            duration = float(lease_duration_seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Execution lease duration must be finite and positive") from exc
        if not math.isfinite(duration) or not 0 < duration <= 3600:
            raise ValueError("Execution lease duration must be finite and in (0, 3600]")
        self.database_path = str(database_path)
        self.lease_duration_seconds = duration
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_plan_executions (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL REFERENCES agent_plans(id),
                    workspace_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'ready', 'running', 'awaiting_confirmation',
                        'completed', 'failed', 'cancelled'
                    )),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_plan_execution_steps (
                    execution_id TEXT NOT NULL REFERENCES agent_plan_executions(id),
                    step_index INTEGER NOT NULL,
                    tool_name TEXT NOT NULL,
                    requires_confirmation INTEGER NOT NULL CHECK(
                        requires_confirmation IN (0, 1)
                    ),
                    status TEXT NOT NULL CHECK(status IN (
                        'pending', 'awaiting_confirmation', 'leased',
                        'completed', 'failed', 'cancelled'
                    )),
                    lease_token TEXT,
                    lease_worker_id TEXT,
                    lease_expires_at TEXT,
                    PRIMARY KEY(execution_id, step_index)
                )"""
            )
            step_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(agent_plan_execution_steps)"
                )
            }
            if "lease_worker_id" not in step_columns:
                connection.execute(
                    "ALTER TABLE agent_plan_execution_steps ADD COLUMN lease_worker_id TEXT"
                )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_plan_execution_events (
                    id TEXT PRIMARY KEY,
                    execution_id TEXT NOT NULL REFERENCES agent_plan_executions(id),
                    workspace_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    details TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS agent_plan_execution_events_no_update
                   BEFORE UPDATE ON agent_plan_execution_events
                   BEGIN SELECT RAISE(ABORT, 'execution events are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS agent_plan_execution_events_no_delete
                   BEFORE DELETE ON agent_plan_execution_events
                   BEGIN SELECT RAISE(ABORT, 'execution events are append-only'); END"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_plan_execution_outbox (
                    id TEXT PRIMARY KEY,
                    execution_id TEXT NOT NULL,
                    step_index INTEGER NOT NULL,
                    workspace_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'pending', 'claimed', 'delivered', 'failed', 'unknown', 'cancelled'
                    )),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    claim_token TEXT,
                    claim_worker_id TEXT,
                    claim_expires_at TEXT,
                    last_error TEXT,
                    UNIQUE(workspace_id, idempotency_key),
                    FOREIGN KEY(execution_id, step_index)
                        REFERENCES agent_plan_execution_steps(execution_id, step_index)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_plan_outbox_pending "
                "ON agent_plan_execution_outbox(status, created_at, id)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_plan_execution_workspace "
                "ON agent_plan_executions(workspace_id, created_at DESC, id DESC)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _scope(workspace_id: str, principal_id: str | None) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("Execution workspace scope is required")
        if workspace_id != workspace_id.strip():
            raise ValueError("Execution workspace scope must be trimmed")
        if principal_id != OWNER_PRINCIPAL_ID:
            raise PermissionError("Only the owner may control Agent Runtime executions")

    @staticmethod
    def _require_execution_id(execution_id: str) -> str:
        if not isinstance(execution_id, str) or not execution_id.strip():
            raise ValueError("Execution ID is required")
        if execution_id != execution_id.strip():
            raise ValueError("Execution ID must be trimmed")
        return execution_id

    @staticmethod
    def _require_plan_id(plan_id: str) -> str:
        if not isinstance(plan_id, str) or not plan_id.strip():
            raise ValueError("Plan ID is required")
        if plan_id != plan_id.strip():
            raise ValueError("Plan ID must be trimmed")
        return plan_id

    @staticmethod
    def _require_step_index(step_index: int) -> int:
        if isinstance(step_index, bool) or not isinstance(step_index, int):
            raise TypeError("Execution step index must be an integer")
        if step_index < 0:
            raise ValueError("Execution step index must be non-negative")
        return step_index

    @staticmethod
    def _require_token(token: str, label: str) -> str:
        if not isinstance(token, str) or not token.strip():
            raise ValueError(f"{label} is required")
        if token != token.strip():
            raise ValueError(f"{label} must be trimmed")
        return token

    @staticmethod
    def _require_operation_id(operation_id: str) -> str:
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise ValueError("Outbox operation ID is required")
        if operation_id != operation_id.strip():
            raise ValueError("Outbox operation ID must be trimmed")
        return operation_id

    @staticmethod
    def _require_worker_id(worker_id: str) -> str:
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("Execution worker ID is required")
        if worker_id != worker_id.strip():
            raise ValueError("Execution worker ID must be trimmed")
        return worker_id

    @staticmethod
    def _now(value: datetime | None = None) -> datetime:
        if value is not None and not isinstance(value, datetime):
            raise TypeError("Execution timestamp must be a datetime")
        result = datetime.now(UTC) if value is None else value
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError("Execution timestamps must include a timezone")
        return result.astimezone(UTC)

    @staticmethod
    def _event(
        connection: sqlite3.Connection,
        execution_id: str,
        workspace_id: str,
        event_type: str,
        actor_id: str,
        occurred_at: str,
        details: str = "{}",
    ) -> None:
        connection.execute(
            """INSERT INTO agent_plan_execution_events(
                id, execution_id, workspace_id, event_type, actor_id,
                occurred_at, details
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (str(uuid4()), execution_id, workspace_id, event_type,
             actor_id, occurred_at, details),
        )

    def create_execution(
        self, plan_id: str, *, workspace_id: str, principal_id: str | None,
        now: datetime | None = None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        self._require_plan_id(plan_id)
        timestamp = self._now(now).isoformat()
        execution_id = str(uuid4())
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            plan = connection.execute(
                """SELECT status, agent_id, steps_json, steps_digest FROM agent_plans
                   WHERE id = ? AND workspace_id = ?""",
                (plan_id, workspace_id),
            ).fetchone()
            if plan is None:
                raise LookupError("Approved Agent Runtime plan was not found")
            if plan["status"] != "approved":
                raise ValueError("Only an approved plan can be prepared for execution")
            existing = connection.execute(
                """SELECT id FROM agent_plan_executions
                   WHERE plan_id = ? AND workspace_id = ?""",
                (plan_id, workspace_id),
            ).fetchone()
            if existing is not None:
                raise ValueError("This approved plan already has an execution record")
            digest = hashlib.sha256(plan["steps_json"].encode("utf-8")).hexdigest()
            if digest != plan["steps_digest"]:
                raise ValueError("Approved plan integrity check failed")
            steps = json.loads(plan["steps_json"])
            profile = AGENT_PROFILES.get(plan["agent_id"])
            if profile is None:
                raise ValueError("Approved plan agent profile is no longer available")
            for step in steps:
                tool_name = step.get("tool_name")
                if tool_name not in profile["tools"] or tool_name not in TOOL_CATALOG:
                    raise ValueError("Approved plan tool is no longer permitted")
                if bool(step.get("requires_separate_approval")) != bool(
                    TOOL_CATALOG[tool_name]["requires_separate_approval"]
                ):
                    raise ValueError("Approved plan approval policy has changed")
            initial_status = (
                "awaiting_confirmation"
                if steps[0]["requires_separate_approval"] else "ready"
            )
            connection.execute(
                """INSERT INTO agent_plan_executions(
                    id, plan_id, workspace_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (execution_id, plan_id, workspace_id, initial_status, timestamp, timestamp),
            )
            for index, step in enumerate(steps):
                needs_confirmation = bool(step["requires_separate_approval"])
                connection.execute(
                    """INSERT INTO agent_plan_execution_steps(
                        execution_id, step_index, tool_name, requires_confirmation,
                        status
                    ) VALUES (?, ?, ?, ?, ?)""",
                    (execution_id, index, step["tool_name"], int(needs_confirmation),
                     "awaiting_confirmation" if needs_confirmation else "pending"),
                )
            self._event(
                connection, execution_id, workspace_id, "execution_prepared",
                principal_id, timestamp, f'{{"step_count": {len(steps)}}}',
            )
        return self.get_execution(
            execution_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def get_execution(
        self, execution_id: str, *, workspace_id: str, principal_id: str | None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        with self._connect() as connection:
            execution = connection.execute(
                """SELECT * FROM agent_plan_executions
                   WHERE id = ? AND workspace_id = ?""",
                (execution_id, workspace_id),
            ).fetchone()
            if execution is None:
                raise LookupError("Agent Runtime execution was not found")
            steps = connection.execute(
                """SELECT step_index, tool_name, requires_confirmation, status,
                          lease_worker_id, lease_expires_at
                   FROM agent_plan_execution_steps
                   WHERE execution_id = ? ORDER BY step_index""",
                (execution_id,),
            ).fetchall()
            events = connection.execute(
                """SELECT event_type, actor_id, occurred_at, details
                   FROM agent_plan_execution_events
                   WHERE execution_id = ? AND workspace_id = ? ORDER BY rowid""",
                (execution_id, workspace_id),
            ).fetchall()
        return {
            **dict(execution),
            "steps": [dict(step) for step in steps],
            "events": [
                {**dict(event), "details": json.loads(event["details"])}
                for event in events
            ],
        }

    def confirm_step(
        self, execution_id: str, step_index: int, *,
        workspace_id: str, principal_id: str | None, now: datetime | None = None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        self._require_step_index(step_index)
        timestamp = self._now(now).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            execution = connection.execute(
                """SELECT status FROM agent_plan_executions
                   WHERE id = ? AND workspace_id = ?""",
                (execution_id, workspace_id),
            ).fetchone()
            if execution is None:
                raise LookupError("Agent Runtime execution was not found")
            if execution["status"] in ("completed", "failed", "cancelled"):
                raise ValueError("Execution is already terminal")
            previous = connection.execute(
                """SELECT status FROM agent_plan_execution_steps
                   WHERE execution_id = ? AND step_index < ? ORDER BY step_index""",
                (execution_id, step_index),
            ).fetchall()
            if any(row["status"] != "completed" for row in previous):
                raise ValueError("Earlier steps must complete before this checkpoint")
            cursor = connection.execute(
                """UPDATE agent_plan_execution_steps SET status = 'pending'
                   WHERE execution_id = ? AND step_index = ?
                   AND status = 'awaiting_confirmation'""",
                (execution_id, step_index),
            )
            if cursor.rowcount != 1:
                raise ValueError("Step is not waiting for human confirmation")
            next_status = "ready"
            connection.execute(
                """UPDATE agent_plan_executions SET status = ?, updated_at = ?
                   WHERE id = ?""",
                (next_status, timestamp, execution_id),
            )
            self._event(
                connection, execution_id, workspace_id, "step_confirmed",
                principal_id, timestamp, f'{{"step_index": {step_index}}}',
            )
        return self.get_execution(
            execution_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def claim_step(
        self, execution_id: str, step_index: int, *, worker_id: str,
        workspace_id: str, principal_id: str | None,
        now: datetime | None = None,
    ) -> str:
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        self._require_step_index(step_index)
        self._require_worker_id(worker_id)
        claimed_at = self._now(now)
        timestamp = claimed_at.isoformat()
        expires = (claimed_at + timedelta(seconds=self.lease_duration_seconds)).isoformat()
        token = str(uuid4())
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            execution = connection.execute(
                """SELECT status FROM agent_plan_executions
                   WHERE id = ? AND workspace_id = ?""",
                (execution_id, workspace_id),
            ).fetchone()
            if execution is None:
                raise LookupError("Agent Runtime execution was not found")
            if execution["status"] in ("completed", "failed", "cancelled", "awaiting_confirmation"):
                raise ValueError("Execution is not ready to lease a step")
            earlier = connection.execute(
                """SELECT status FROM agent_plan_execution_steps
                   WHERE execution_id = ? AND step_index < ?""",
                (execution_id, step_index),
            ).fetchall()
            if any(row["status"] != "completed" for row in earlier):
                raise ValueError("Steps must be claimed and completed in order")
            cursor = connection.execute(
                """UPDATE agent_plan_execution_steps
                   SET status = 'leased', lease_token = ?, lease_worker_id = ?, lease_expires_at = ?
                   WHERE execution_id = ? AND step_index = ? AND status = 'pending'""",
                (token, worker_id, expires, execution_id, step_index),
            )
            if cursor.rowcount != 1:
                raise ValueError("Step is not pending or is awaiting confirmation")
            connection.execute(
                """UPDATE agent_plan_executions SET status = 'running', updated_at = ?
                   WHERE id = ?""",
                (timestamp, execution_id),
            )
            self._event(
                connection, execution_id, workspace_id, "step_leased",
                principal_id, timestamp, f'{{"step_index": {step_index}}}',
            )
        return token

    def renew_step_lease(
        self, execution_id: str, step_index: int, *, lease_token: str,
        worker_id: str, workspace_id: str, principal_id: str | None,
        now: datetime | None = None,
    ) -> None:
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        self._require_step_index(step_index)
        self._require_worker_id(worker_id)
        self._require_token(lease_token, "Execution lease token")
        renewed_at = self._now(now)
        timestamp = renewed_at.isoformat()
        expires = (
            renewed_at + timedelta(seconds=self.lease_duration_seconds)
        ).isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE agent_plan_execution_steps
                   SET lease_expires_at = ?
                   WHERE execution_id = ? AND step_index = ? AND status = 'leased'
                   AND lease_token = ? AND lease_worker_id = ?
                   AND lease_expires_at > ?
                   AND EXISTS (
                       SELECT 1 FROM agent_plan_executions e
                       WHERE e.id = ? AND e.workspace_id = ? AND e.status = 'running'
                   )""",
                (expires, execution_id, step_index, lease_token, worker_id,
                 timestamp, execution_id, workspace_id),
            )
            if cursor.rowcount != 1:
                raise AgentPlanExecutionLeaseLost(
                    "Step lease is expired, revoked, or owned by another worker"
                )

    @contextmanager
    def owned_step_effect_transaction(
        self, execution_id: str, step_index: int, *, lease_token: str,
        worker_id: str, workspace_id: str, principal_id: str | None,
        now: datetime | None = None,
    ):
        """Fence same-database effects behind a live worker-owned step lease.

        The write lock serializes this transaction against cancellation,
        recovery, and lease replacement. Callers must keep effects in this
        SQLite database transaction; remote effects require an outbox and
        idempotency protocol instead.
        """
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        self._require_step_index(step_index)
        self._require_worker_id(worker_id)
        self._require_token(lease_token, "Execution lease token")
        started_at = self._now(now)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            lease = connection.execute(
                """SELECT s.lease_expires_at
                   FROM agent_plan_execution_steps s
                   JOIN agent_plan_executions e ON e.id = s.execution_id
                   WHERE s.execution_id = ? AND s.step_index = ?
                   AND s.status = 'leased' AND s.lease_token = ?
                   AND s.lease_worker_id = ? AND s.lease_expires_at > ?
                   AND e.workspace_id = ? AND e.status = 'running'""",
                (execution_id, step_index, lease_token, worker_id,
                 started_at.isoformat(), workspace_id),
            ).fetchone()
            if lease is None:
                raise AgentPlanExecutionLeaseLost(
                    "Step effect requires a live lease owned by this worker"
                )
            yield connection
            committed_at = self._now().isoformat()
            if lease["lease_expires_at"] <= committed_at:
                raise AgentPlanExecutionLeaseLost(
                    "Step lease expired before the effect transaction could commit"
                )
            self._event(
                connection, execution_id, workspace_id, "step_effect_committed",
                principal_id, committed_at, f'{{"step_index": {step_index}}}',
            )

    def complete_step(
        self, execution_id: str, step_index: int, *, lease_token: str,
        worker_id: str, workspace_id: str, principal_id: str | None,
        now: datetime | None = None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        self._require_step_index(step_index)
        self._require_worker_id(worker_id)
        self._require_token(lease_token, "Execution lease token")
        timestamp = self._now(now).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """UPDATE agent_plan_execution_steps
                   SET status = 'completed', lease_token = NULL, lease_worker_id = NULL, lease_expires_at = NULL
                   WHERE execution_id = ? AND step_index = ? AND status = 'leased'
                   AND lease_token = ? AND lease_worker_id = ? AND lease_expires_at > ?
                   AND EXISTS (
                       SELECT 1 FROM agent_plan_executions e
                       WHERE e.id = ? AND e.workspace_id = ?
                       AND e.status IN ('running', 'ready')
                   )""",
                (execution_id, step_index, lease_token, worker_id, timestamp,
                 execution_id, workspace_id),
            )
            if cursor.rowcount != 1:
                raise AgentPlanExecutionLeaseLost(
                    "Step lease is expired, revoked, or owned by another worker"
                )
            remaining = connection.execute(
                """SELECT status FROM agent_plan_execution_steps
                   WHERE execution_id = ? AND status != 'completed'
                   ORDER BY step_index""",
                (execution_id,),
            ).fetchall()
            if not remaining:
                status = "completed"
            elif remaining[0]["status"] == "awaiting_confirmation":
                status = "awaiting_confirmation"
            else:
                status = "ready"
            connection.execute(
                """UPDATE agent_plan_executions SET status = ?, updated_at = ?
                   WHERE id = ? AND workspace_id = ?""",
                (status, timestamp, execution_id, workspace_id),
            )
            self._event(
                connection, execution_id, workspace_id, "step_completed",
                principal_id, timestamp, f'{{"step_index": {step_index}}}',
            )
        return self.get_execution(
            execution_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def cancel_execution(
        self, execution_id: str, *, workspace_id: str,
        principal_id: str | None, now: datetime | None = None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        timestamp = self._now(now).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT status FROM agent_plan_executions
                   WHERE id = ? AND workspace_id = ?""",
                (execution_id, workspace_id),
            ).fetchone()
            if row is None:
                raise LookupError("Agent Runtime execution was not found")
            if row["status"] in ("completed", "failed", "cancelled"):
                raise ValueError("Execution is already terminal")
            pending_operations = connection.execute(
                """SELECT id FROM agent_plan_execution_outbox
                   WHERE execution_id = ? AND workspace_id = ? AND status = 'pending'""",
                (execution_id, workspace_id),
            ).fetchall()
            for operation in pending_operations:
                connection.execute(
                    """UPDATE agent_plan_execution_outbox
                       SET status = 'cancelled', updated_at = ?, last_error = ?
                       WHERE id = ? AND status = 'pending'""",
                    (timestamp, "Execution cancelled before dispatch", operation["id"]),
                )
                self._event(
                    connection, execution_id, workspace_id,
                    "outbox_delivery_cancelled", principal_id, timestamp,
                    json.dumps({"operation_id": operation["id"], "reason": "execution_cancelled"}),
                )
            claimed_operations = connection.execute(
                """SELECT id FROM agent_plan_execution_outbox
                   WHERE execution_id = ? AND workspace_id = ? AND status = 'claimed'""",
                (execution_id, workspace_id),
            ).fetchall()
            for operation in claimed_operations:
                connection.execute(
                    """UPDATE agent_plan_execution_outbox
                       SET status = 'unknown', claim_token = NULL,
                           claim_worker_id = NULL, claim_expires_at = NULL,
                           updated_at = ?, last_error = ?
                       WHERE id = ? AND status = 'claimed'""",
                    (timestamp, "Execution cancelled while delivery outcome may be in flight", operation["id"]),
                )
                self._event(
                    connection, execution_id, workspace_id,
                    "outbox_delivery_unknown", principal_id, timestamp,
                    json.dumps({"operation_id": operation["id"], "reason": "execution_cancelled"}),
                )
            connection.execute(
                """UPDATE agent_plan_execution_steps
                   SET status = 'cancelled', lease_token = NULL, lease_worker_id = NULL, lease_expires_at = NULL
                   WHERE execution_id = ? AND status != 'completed'""",
                (execution_id,),
            )
            connection.execute(
                """UPDATE agent_plan_executions SET status = 'cancelled', updated_at = ?
                   WHERE id = ? AND workspace_id = ?""",
                (timestamp, execution_id, workspace_id),
            )
            self._event(
                connection, execution_id, workspace_id, "execution_cancelled",
                principal_id, timestamp,
            )
        return self.get_execution(
            execution_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def recover_expired_steps(
        self, *, workspace_id: str, principal_id: str | None,
        now: datetime | None = None,
    ) -> int:
        self._scope(workspace_id, principal_id)
        timestamp = self._now(now).isoformat()
        recovered = 0
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """SELECT s.execution_id, s.step_index
                   FROM agent_plan_execution_steps s
                   JOIN agent_plan_executions e ON e.id = s.execution_id
                   WHERE e.workspace_id = ? AND e.status = 'running'
                   AND s.status = 'leased' AND s.lease_expires_at <= ?""",
                (workspace_id, timestamp),
            ).fetchall()
            for row in rows:
                connection.execute(
                    """UPDATE agent_plan_execution_steps
                       SET status = 'failed', lease_token = NULL, lease_worker_id = NULL, lease_expires_at = NULL
                       WHERE execution_id = ? AND step_index = ? AND status = 'leased'""",
                    (row["execution_id"], row["step_index"]),
                )
                connection.execute(
                    """UPDATE agent_plan_executions SET status = 'failed', updated_at = ?
                       WHERE id = ? AND workspace_id = ? AND status = 'running'""",
                    (timestamp, row["execution_id"], workspace_id),
                )
                pending_operations = connection.execute(
                    """SELECT id FROM agent_plan_execution_outbox
                       WHERE execution_id = ? AND workspace_id = ? AND status = 'pending'""",
                    (row["execution_id"], workspace_id),
                ).fetchall()
                for operation in pending_operations:
                    connection.execute(
                        """UPDATE agent_plan_execution_outbox
                           SET status = 'cancelled', updated_at = ?, last_error = ?
                           WHERE id = ? AND status = 'pending'""",
                        (
                            timestamp,
                            "Execution failed after its step lease expired",
                            operation["id"],
                        ),
                    )
                    self._event(
                        connection, row["execution_id"], workspace_id,
                        "outbox_delivery_cancelled", principal_id, timestamp,
                        json.dumps({
                            "operation_id": operation["id"],
                            "reason": "step_lease_expired",
                        }, sort_keys=True, separators=(",", ":")),
                    )
                claimed_operations = connection.execute(
                    """SELECT id FROM agent_plan_execution_outbox
                       WHERE execution_id = ? AND workspace_id = ? AND status = 'claimed'""",
                    (row["execution_id"], workspace_id),
                ).fetchall()
                for operation in claimed_operations:
                    connection.execute(
                        """UPDATE agent_plan_execution_outbox
                           SET status = 'unknown', claim_token = NULL,
                               claim_worker_id = NULL, claim_expires_at = NULL,
                               updated_at = ?, last_error = ?
                           WHERE id = ? AND status = 'claimed'""",
                        (
                            timestamp,
                            "Execution step lease expired while delivery may be in flight",
                            operation["id"],
                        ),
                    )
                    self._event(
                        connection, row["execution_id"], workspace_id,
                        "outbox_delivery_unknown", principal_id, timestamp,
                        json.dumps({
                            "operation_id": operation["id"],
                            "reason": "step_lease_expired",
                        }, sort_keys=True, separators=(",", ":")),
                    )
                self._event(
                    connection, row["execution_id"], workspace_id, "step_lease_expired",
                    principal_id, timestamp, f'{{"step_index": {row["step_index"]}}}',
                )
                recovered += 1
        return recovered


    def enqueue_external_operation(
        self, execution_id: str, step_index: int, *, idempotency_key: str,
        payload, lease_token: str, worker_id: str, workspace_id: str,
        principal_id: str | None, now: datetime | None = None,
    ) -> dict:
        """Persist an external-operation intent without delivering it.

        The outbox row and audit event commit atomically under the current
        worker lease. Reusing a key with the same scope and payload is safe;
        changing the payload or scope for an existing key is rejected.
        Delivery is deliberately a separate, not-yet-enabled concern.
        """
        self._scope(workspace_id, principal_id)
        self._require_execution_id(execution_id)
        self._require_step_index(step_index)
        self._require_worker_id(worker_id)
        self._require_token(lease_token, "Execution lease token")
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("A non-empty idempotency key is required")
        if len(idempotency_key) > 200 or idempotency_key != idempotency_key.strip():
            raise ValueError("Idempotency key must be trimmed and at most 200 characters")
        try:
            payload_json = json.dumps(
                payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Outbox payload must be finite JSON data") from exc
        payload_digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        timestamp = self._now(now).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            lease = connection.execute(
                """SELECT 1
                   FROM agent_plan_execution_steps s
                   JOIN agent_plan_executions e ON e.id = s.execution_id
                   WHERE s.execution_id = ? AND s.step_index = ?
                   AND s.status = 'leased' AND s.lease_token = ?
                   AND s.lease_worker_id = ? AND s.lease_expires_at > ?
                   AND e.workspace_id = ? AND e.status = 'running'""",
                (execution_id, step_index, lease_token, worker_id,
                 timestamp, workspace_id),
            ).fetchone()
            if lease is None:
                raise AgentPlanExecutionLeaseLost(
                    "Outbox enqueue requires a live lease owned by this worker"
                )
            existing = connection.execute(
                """SELECT * FROM agent_plan_execution_outbox
                   WHERE workspace_id = ? AND idempotency_key = ?""",
                (workspace_id, idempotency_key),
            ).fetchone()
            if existing is not None:
                if (
                    existing["execution_id"] != execution_id
                    or existing["step_index"] != step_index
                    or existing["payload_digest"] != payload_digest
                ):
                    raise ValueError(
                        "Idempotency key is already bound to a different operation"
                    )
                return {
                    **dict(existing),
                    "payload": json.loads(existing["payload_json"]),
                    "duplicate": True,
                }
            operation_id = str(uuid4())
            connection.execute(
                """INSERT INTO agent_plan_execution_outbox(
                    id, execution_id, step_index, workspace_id, idempotency_key,
                    payload_json, payload_digest, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                (operation_id, execution_id, step_index, workspace_id,
                 idempotency_key, payload_json, payload_digest, timestamp, timestamp),
            )
            self._event(
                connection, execution_id, workspace_id, "outbox_operation_enqueued",
                principal_id, timestamp,
                json.dumps({
                    "operation_id": operation_id,
                    "step_index": step_index,
                    "idempotency_key": idempotency_key,
                    "payload_digest": payload_digest,
                }, sort_keys=True, separators=(",", ":")),
            )
            row = connection.execute(
                "SELECT * FROM agent_plan_execution_outbox WHERE id = ?",
                (operation_id,),
            ).fetchone()
        return {**dict(row), "payload": json.loads(row["payload_json"]), "duplicate": False}

    def get_outbox_operation(
        self, operation_id: str, *, workspace_id: str,
        principal_id: str | None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        self._require_operation_id(operation_id)
        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_plan_execution_outbox
                   WHERE id = ? AND workspace_id = ?""",
                (operation_id, workspace_id),
            ).fetchone()
        if row is None:
            raise LookupError("Outbox operation was not found")
        return {**dict(row), "payload": json.loads(row["payload_json"])}


    def claim_outbox_operation(
        self, *, worker_id: str, workspace_id: str, principal_id: str | None,
        lease_duration_seconds: float = 30, now: datetime | None = None,
    ) -> dict | None:
        """Claim one pending intent; never reclaim an expired ambiguous attempt."""
        self._scope(workspace_id, principal_id)
        self._require_worker_id(worker_id)
        if isinstance(lease_duration_seconds, bool) or not isinstance(
            lease_duration_seconds, (int, float)
        ):
            raise TypeError("Outbox lease duration must be finite and in (0, 3600]")
        try:
            duration = float(lease_duration_seconds)
        except (OverflowError, ValueError) as exc:
            raise ValueError(
                "Outbox lease duration must be finite and in (0, 3600]"
            ) from exc
        if not math.isfinite(duration) or not 0 < duration <= 3600:
            raise ValueError("Outbox lease duration must be finite and in (0, 3600]")
        current = self._now(now)
        timestamp = current.isoformat()
        expires = (current + timedelta(seconds=lease_duration_seconds)).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            expired = connection.execute(
                """SELECT id, execution_id FROM agent_plan_execution_outbox
                   WHERE workspace_id = ? AND status = 'claimed'
                   AND claim_expires_at <= ?""",
                (workspace_id, timestamp),
            ).fetchall()
            for item in expired:
                connection.execute(
                    """UPDATE agent_plan_execution_outbox
                       SET status = 'unknown', claim_token = NULL,
                           claim_worker_id = NULL, claim_expires_at = NULL,
                           updated_at = ?, last_error = ?
                       WHERE id = ? AND status = 'claimed'""",
                    (timestamp, "Claim expired; external outcome is ambiguous", item["id"]),
                )
                self._event(
                    connection, item["execution_id"], workspace_id,
                    "outbox_delivery_unknown", principal_id, timestamp,
                    json.dumps({"operation_id": item["id"], "reason": "claim_expired"}),
                )
            row = connection.execute(
                """SELECT * FROM agent_plan_execution_outbox
                   WHERE workspace_id = ? AND status = 'pending'
                   ORDER BY created_at, id LIMIT 1""",
                (workspace_id,),
            ).fetchone()
            if row is None:
                return None
            token = str(uuid4())
            connection.execute(
                """UPDATE agent_plan_execution_outbox
                   SET status = 'claimed', attempt_count = attempt_count + 1,
                       claim_token = ?, claim_worker_id = ?, claim_expires_at = ?,
                       updated_at = ?
                   WHERE id = ? AND status = 'pending'""",
                (token, worker_id, expires, timestamp, row["id"]),
            )
            self._event(
                connection, row["execution_id"], workspace_id,
                "outbox_delivery_claimed", principal_id, timestamp,
                json.dumps({
                    "operation_id": row["id"], "worker_id": worker_id,
                    "attempt": row["attempt_count"] + 1,
                }, sort_keys=True, separators=(",", ":")),
            )
            claimed = connection.execute(
                "SELECT * FROM agent_plan_execution_outbox WHERE id = ?",
                (row["id"],),
            ).fetchone()
        return {
            **dict(claimed), "payload": json.loads(claimed["payload_json"])
        }

    def record_outbox_outcome(
        self, operation_id: str, *, claim_token: str, worker_id: str,
        outcome: str, workspace_id: str, principal_id: str | None,
        error: str | None = None, now: datetime | None = None,
    ) -> dict:
        """Record an explicit adapter result; ambiguous outcomes are terminal."""
        self._scope(workspace_id, principal_id)
        self._require_operation_id(operation_id)
        self._require_worker_id(worker_id)
        self._require_token(claim_token, "Outbox claim token")
        if not isinstance(outcome, str) or outcome not in {"delivered", "failed", "unknown"}:
            raise ValueError("Outbox outcome must be delivered, failed, or unknown")
        if error is not None and (not isinstance(error, str) or len(error) > 2000):
            raise ValueError("Outbox error must be text of at most 2000 characters")
        timestamp = self._now(now).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT * FROM agent_plan_execution_outbox
                   WHERE id = ? AND workspace_id = ? AND status = 'claimed'
                   AND claim_token = ? AND claim_worker_id = ?
                   AND claim_expires_at > ?""",
                (operation_id, workspace_id, claim_token, worker_id, timestamp),
            ).fetchone()
            if row is None:
                raise AgentPlanExecutionLeaseLost(
                    "Outbox claim is missing, expired, or owned by another worker"
                )
            connection.execute(
                """UPDATE agent_plan_execution_outbox
                   SET status = ?, claim_token = NULL, claim_worker_id = NULL,
                       claim_expires_at = NULL, updated_at = ?, last_error = ?
                   WHERE id = ? AND status = 'claimed'""",
                (outcome, timestamp, error, operation_id),
            )
            self._event(
                connection, row["execution_id"], workspace_id,
                f"outbox_delivery_{outcome}", principal_id, timestamp,
                json.dumps({
                    "operation_id": operation_id, "worker_id": worker_id,
                    "attempt": row["attempt_count"], "error": error,
                }, sort_keys=True, separators=(",", ":")),
            )
            updated = connection.execute(
                "SELECT * FROM agent_plan_execution_outbox WHERE id = ?",
                (operation_id,),
            ).fetchone()
        return {**dict(updated), "payload": json.loads(updated["payload_json"])}


    def resolve_outbox_unknown(
        self, operation_id: str, *, resolution: str, note: str,
        workspace_id: str, principal_id: str | None,
        now: datetime | None = None,
    ) -> dict:
        """Let the owner close an ambiguous delivery after out-of-band review.

        This is a terminal reconciliation only: it never requeues or retries
        the external operation. The required note is preserved in the audit
        event so the human decision has an accountable rationale.
        """
        self._scope(workspace_id, principal_id)
        self._require_operation_id(operation_id)
        if not isinstance(resolution, str) or resolution not in {
            "confirmed_delivered", "confirmed_not_delivered"
        }:
            raise ValueError(
                "Outbox resolution must be confirmed_delivered or confirmed_not_delivered"
            )
        if not isinstance(note, str) or not note.strip() or len(note) > 2000:
            raise ValueError("Outbox resolution requires a note of 1 to 2000 characters")
        timestamp = self._now(now).isoformat()
        status = "delivered" if resolution == "confirmed_delivered" else "failed"
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT * FROM agent_plan_execution_outbox
                   WHERE id = ? AND workspace_id = ? AND status = 'unknown'""",
                (operation_id, workspace_id),
            ).fetchone()
            if row is None:
                raise LookupError("Unknown outbox operation was not found")
            connection.execute(
                """UPDATE agent_plan_execution_outbox
                   SET status = ?, updated_at = ?, last_error = ?
                   WHERE id = ? AND workspace_id = ? AND status = 'unknown'""",
                (status, timestamp, None if status == "delivered" else note,
                 operation_id, workspace_id),
            )
            self._event(
                connection, row["execution_id"], workspace_id,
                "outbox_delivery_reconciled", principal_id, timestamp,
                json.dumps({
                    "operation_id": operation_id,
                    "resolution": resolution,
                    "status": status,
                    "note": note.strip(),
                }, sort_keys=True, separators=(",", ":")),
            )
            updated = connection.execute(
                "SELECT * FROM agent_plan_execution_outbox WHERE id = ?",
                (operation_id,),
            ).fetchone()
        return {**dict(updated), "payload": json.loads(updated["payload_json"])}