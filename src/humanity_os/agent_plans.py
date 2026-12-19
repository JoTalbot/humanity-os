"""Owner-gated, non-executing Agent Runtime plan proposals."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from humanity_os.agent_runtime import AGENT_PROFILES, TOOL_CATALOG
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


class AgentPlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: str = Field(min_length=1, max_length=100)
    arguments: dict[str, object] = Field(default_factory=dict)


class AgentPlanProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    steps: list[AgentPlanStep] = Field(min_length=1, max_length=10)


class AgentPlanStore:
    """Persist proposed plans and owner decisions; never execute plan steps."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_plans (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    principal_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    steps_digest TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'awaiting_approval', 'approved', 'cancelled'
                    )),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    decided_by TEXT
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_plan_events (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL REFERENCES agent_plans(id),
                    workspace_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    details TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS agent_plan_events_no_update
                   BEFORE UPDATE ON agent_plan_events
                   BEGIN SELECT RAISE(ABORT, 'agent plan events are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS agent_plan_events_no_delete
                   BEFORE DELETE ON agent_plan_events
                   BEGIN SELECT RAISE(ABORT, 'agent plan events are append-only'); END"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_plans_workspace_created "
                "ON agent_plans(workspace_id, created_at DESC, id DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_plan_events_plan "
                "ON agent_plan_events(plan_id, occurred_at, id)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _scope(workspace_id: str, principal_id: str | None) -> None:
        if not isinstance(workspace_id, str) or not workspace_id:
            raise ValueError("Agent plan workspace scope is required")
        if principal_id != OWNER_PRINCIPAL_ID:
            raise PermissionError("Only the owner may manage Agent Runtime plans")

    @staticmethod
    def _validate_steps(proposal: AgentPlanProposal) -> list[dict]:
        profile = AGENT_PROFILES.get(proposal.agent_id)
        if profile is None:
            raise LookupError("Agent profile was not found")
        normalized: list[dict] = []
        for step in proposal.steps:
            if step.tool_name not in profile["tools"]:
                raise PermissionError("Tool is not granted to this agent profile")
            encoded = json.dumps(
                step.arguments, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            if len(encoded) > 20_000:
                raise ValueError("Agent plan step arguments exceed the 20,000-byte limit")
            normalized.append({
                "tool_name": step.tool_name,
                "arguments": step.arguments,
                "requires_separate_approval": bool(
                    TOOL_CATALOG[step.tool_name]["requires_separate_approval"]
                ),
            })
        return normalized

    @staticmethod
    def _event(
        connection: sqlite3.Connection, plan_id: str, workspace_id: str,
        event_type: str, actor_id: str, occurred_at: str, details: dict,
    ) -> None:
        connection.execute(
            """INSERT INTO agent_plan_events(
                id, plan_id, workspace_id, event_type, actor_id, occurred_at, details
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                str(uuid4()), plan_id, workspace_id, event_type, actor_id,
                occurred_at,
                json.dumps(details, ensure_ascii=False, sort_keys=True),
            ),
        )

    def create_plan(
        self, proposal: AgentPlanProposal, *, workspace_id: str,
        principal_id: str | None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        steps = self._validate_steps(proposal)
        serialized = json.dumps(
            steps, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        now = datetime.now(UTC).isoformat()
        plan_id = str(uuid4())
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO agent_plans(
                    id, workspace_id, principal_id, agent_id, title, steps_json,
                    steps_digest, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'awaiting_approval', ?, ?)""",
                (
                    plan_id, workspace_id, principal_id, proposal.agent_id,
                    proposal.title, serialized, digest, now, now,
                ),
            )
            self._event(
                connection, plan_id, workspace_id, "plan_proposed",
                principal_id, now,
                {"agent_id": proposal.agent_id, "step_count": len(steps),
                 "steps_digest": digest},
            )
        return self.get_plan(
            plan_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def get_plan(
        self, plan_id: str, *, workspace_id: str, principal_id: str | None,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_plans WHERE id = ? AND workspace_id = ?",
                (plan_id, workspace_id),
            ).fetchone()
            if row is None:
                raise LookupError("Agent plan was not found")
            events = connection.execute(
                """SELECT event_type, actor_id, occurred_at, details
                   FROM agent_plan_events WHERE plan_id = ? AND workspace_id = ?
                   ORDER BY occurred_at, id""",
                (plan_id, workspace_id),
            ).fetchall()
        result = dict(row)
        result["steps"] = json.loads(result.pop("steps_json"))
        result["events"] = [
            {**dict(event), "details": json.loads(event["details"])}
            for event in events
        ]
        return result

    def list_plans(
        self, *, workspace_id: str, principal_id: str | None, limit: int = 50,
    ) -> list[dict]:
        self._scope(workspace_id, principal_id)
        if not 1 <= limit <= 100:
            raise ValueError("Agent plan limit must be between 1 and 100")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT id, workspace_id, principal_id, agent_id, title,
                          steps_digest, status, created_at, updated_at, decided_by
                   FROM agent_plans WHERE workspace_id = ?
                   ORDER BY created_at DESC, id DESC LIMIT ?""",
                (workspace_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def _decide(
        self, plan_id: str, *, workspace_id: str, principal_id: str | None,
        target: str,
    ) -> dict:
        self._scope(workspace_id, principal_id)
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status FROM agent_plans WHERE id = ? AND workspace_id = ?",
                (plan_id, workspace_id),
            ).fetchone()
            if row is None:
                raise LookupError("Agent plan was not found")
            if row["status"] != "awaiting_approval":
                raise ValueError("Only a plan awaiting approval can be approved or cancelled")
            connection.execute(
                """UPDATE agent_plans SET status = ?, updated_at = ?, decided_by = ?
                   WHERE id = ? AND workspace_id = ? AND status = 'awaiting_approval'""",
                (target, now, principal_id, plan_id, workspace_id),
            )
            self._event(
                connection, plan_id, workspace_id,
                "plan_approved" if target == "approved" else "plan_cancelled",
                principal_id, now, {"status": target},
            )
        return self.get_plan(
            plan_id, workspace_id=workspace_id, principal_id=principal_id
        )

    def approve_plan(
        self, plan_id: str, *, workspace_id: str, principal_id: str | None,
    ) -> dict:
        return self._decide(
            plan_id, workspace_id=workspace_id, principal_id=principal_id,
            target="approved",
        )

    def cancel_plan(
        self, plan_id: str, *, workspace_id: str, principal_id: str | None,
    ) -> dict:
        return self._decide(
            plan_id, workspace_id=workspace_id, principal_id=principal_id,
            target="cancelled",
        )
