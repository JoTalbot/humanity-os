"""Append-only human-reviewed epistemic assessments for claim nodes."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from humanity_os.memory import MemoryStore
from humanity_os.models import ClaimAssessment
from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
)


class ClaimAssessmentStore:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS claim_assessments (
                    id TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL REFERENCES claims(id),
                    assessed_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_claim_assessments_claim_time "
                "ON claim_assessments(claim_id, assessed_at DESC, id DESC)"
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS claim_assessments_no_update
                   BEFORE UPDATE ON claim_assessments
                   BEGIN SELECT RAISE(ABORT, 'claim assessments are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS claim_assessments_no_delete
                   BEFORE DELETE ON claim_assessments
                   BEGIN SELECT RAISE(ABORT, 'claim assessments are append-only'); END"""
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def create(
        self, assessment: ClaimAssessment, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimAssessment:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            MemoryStore._require_event_authorship_registry(connection)
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                raise PermissionError(
                    "Cannot create claim assessments without resource authorship metadata"
                )
            parent = connection.execute(
                """SELECT k.visibility, a.actor_id AS author_id
                   FROM claims c
                   JOIN knowledge k ON k.id = c.knowledge_id
                   LEFT JOIN resource_authorship a
                     ON a.resource_type = 'knowledge' AND a.resource_id = k.id
                    AND a.workspace_id = k.workspace_id
                   WHERE c.id = ? AND c.workspace_id = ? AND k.workspace_id = ?""",
                (assessment.claim_id, workspace_id, workspace_id),
            ).fetchone()
            private_parent = parent is not None and parent["visibility"] == "private"
            if parent is None:
                raise ValueError("Claim must belong to the same workspace as its assessment")
            if private_parent and (
                actor_id is None or parent["author_id"] != actor_id
            ):
                raise PermissionError("Private knowledge assessments are visible only to their author")
            connection.execute(
                """INSERT INTO claim_assessments(
                       id, claim_id, assessed_at, payload, workspace_id
                   ) VALUES (?, ?, ?, ?, ?)""",
                (
                    assessment.id,
                    assessment.claim_id,
                    assessment.assessed_at.isoformat(),
                    assessment.model_dump_json(),
                    workspace_id,
                ),
            )
            authorship_recorded = record_resource_authorship(
                connection, resource_type="claim_assessments", resource_id=assessment.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="personal_private" if private_parent else "workspace",
                created_at=assessment.assessed_at.isoformat(),
            )
            if not authorship_recorded:
                raise PermissionError(
                    "Cannot create claim assessments without resource authorship metadata"
                )
        return assessment

    def list_for_claim(
        self, claim_id: str, limit: int = 100, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimAssessment]:
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        if workspace_id is None:
            return []
        sql = "SELECT payload FROM claim_assessments WHERE claim_id = ?"
        params: list[object] = [claim_id]
        sql += " AND workspace_id = ?"
        params.append(workspace_id)
        sql += """ AND EXISTS (
                SELECT 1 FROM claims c
                JOIN knowledge k ON k.id = c.knowledge_id
                WHERE c.id = claim_assessments.claim_id
                  AND c.workspace_id = claim_assessments.workspace_id
                  AND k.workspace_id = claim_assessments.workspace_id
                  AND (k.visibility != 'private' OR EXISTS (
                      SELECT 1 FROM resource_authorship a
                      WHERE a.resource_type = 'knowledge' AND a.resource_id = k.id
                        AND a.workspace_id = k.workspace_id
                        AND a.actor_kind = 'human' AND a.actor_id = ?
                  ))
            )"""
        params.append(principal_id)
        sql += " ORDER BY assessed_at DESC, id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            MemoryStore._require_event_authorship_registry(connection)
            rows = connection.execute(sql, params).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    def latest_for_claims(
        self, claim_ids: list[str], *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimAssessment]:
        if not claim_ids or workspace_id is None:
            return []
        placeholders = ",".join("?" for _ in claim_ids)
        scope = ""
        params: list[object] = [*claim_ids]
        scope = " AND workspace_id = ?"
        params.append(workspace_id)
        visibility = ""
        visibility = """ AND EXISTS (
                SELECT 1 FROM claims c
                JOIN knowledge k ON k.id = c.knowledge_id
                WHERE c.id = claim_assessments.claim_id
                  AND c.workspace_id = claim_assessments.workspace_id
                  AND k.workspace_id = claim_assessments.workspace_id
                  AND (k.visibility != 'private' OR EXISTS (
                      SELECT 1 FROM resource_authorship a
                      WHERE a.resource_type = 'knowledge' AND a.resource_id = k.id
                        AND a.workspace_id = k.workspace_id
                        AND a.actor_kind = 'human' AND a.actor_id = ?
                  ))
            )"""
        params.append(principal_id)
        with self._connect() as connection:
            MemoryStore._require_event_authorship_registry(connection)
            rows = connection.execute(
                f"""SELECT payload FROM (
                        SELECT payload, claim_id,
                               ROW_NUMBER() OVER (
                                   PARTITION BY claim_id
                                   ORDER BY assessed_at DESC, id DESC
                               ) AS position
                        FROM claim_assessments
                        WHERE claim_id IN ({placeholders}){scope}{visibility}
                    ) WHERE position = 1
                    ORDER BY claim_id""",
                params,
            ).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            ClaimAssessment.model_validate_json(payload)
