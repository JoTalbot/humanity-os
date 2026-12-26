"""Append-only persistence for human-reviewed evidence assessments."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from humanity_os.memory import MemoryStore
from humanity_os.models import EvidenceAssessment
from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
)


class EvidenceAssessmentStore:
    """Stores assessment events separately from immutable source declarations."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS evidence_assessments (
                    id TEXT PRIMARY KEY,
                    knowledge_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    assessed_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_evidence_assessments_source_time
                   ON evidence_assessments(knowledge_id, source_id, assessed_at DESC, id DESC)"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS evidence_assessments_no_update
                   BEFORE UPDATE ON evidence_assessments
                   BEGIN SELECT RAISE(ABORT, 'evidence assessments are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS evidence_assessments_no_delete
                   BEFORE DELETE ON evidence_assessments
                   BEGIN SELECT RAISE(ABORT, 'evidence assessments are append-only'); END"""
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def create(
        self, assessment: EvidenceAssessment, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> EvidenceAssessment:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            MemoryStore._require_event_authorship_registry(connection)
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                raise PermissionError(
                    "Cannot create evidence assessments without resource authorship metadata"
                )
            parent = connection.execute(
                """SELECT k.visibility, a.actor_id AS author_id
                   FROM knowledge k
                   LEFT JOIN resource_authorship a
                     ON a.resource_type = 'knowledge' AND a.resource_id = k.id
                    AND a.workspace_id = k.workspace_id
                   WHERE k.id = ? AND k.workspace_id = ?""",
                (assessment.knowledge_id, workspace_id),
            ).fetchone()
            if parent is None:
                raise ValueError(
                    "Knowledge must belong to the same workspace as its evidence assessment"
                )
            private_parent = parent["visibility"] == "private"
            if private_parent and (
                actor_id is None or parent["author_id"] != actor_id
            ):
                raise PermissionError("Private knowledge assessments are visible only to their author")
            connection.execute(
                """INSERT INTO evidence_assessments(
                       id, knowledge_id, source_id, assessed_at, payload, workspace_id
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    assessment.id,
                    assessment.knowledge_id,
                    assessment.source_id,
                    assessment.assessed_at.isoformat(),
                    assessment.model_dump_json(),
                    workspace_id,
                ),
            )
            authorship_recorded = record_resource_authorship(
                connection, resource_type="evidence_assessments", resource_id=assessment.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="personal_private" if private_parent else "workspace",
                created_at=assessment.assessed_at.isoformat(),
            )
            if not authorship_recorded:
                raise PermissionError(
                    "Cannot create evidence assessments without resource authorship metadata"
                )
        return assessment

    def list_for_knowledge(
        self, knowledge_id: str, limit: int = 100, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[EvidenceAssessment]:
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        if workspace_id is None:
            return []
        sql = """SELECT payload FROM evidence_assessments
                   WHERE knowledge_id = ?"""
        params: list[object] = [knowledge_id]
        sql += " AND workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            MemoryStore._require_event_authorship_registry(connection)
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship:
                sql += """ AND EXISTS (
                    SELECT 1 FROM knowledge k
                    WHERE k.id = evidence_assessments.knowledge_id
                      AND k.workspace_id = evidence_assessments.workspace_id
                      AND (k.visibility != 'private' OR EXISTS (
                          SELECT 1 FROM resource_authorship a
                          WHERE a.resource_type = 'knowledge' AND a.resource_id = k.id
                            AND a.workspace_id = k.workspace_id
                            AND a.actor_kind = 'human' AND a.actor_id = ?
                      ))
                )"""
                params.append(principal_id)
            else:
                sql += " AND 0 = 1"
            sql += " ORDER BY assessed_at DESC, id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            EvidenceAssessment.model_validate_json(payload)


    def latest_for_knowledge(
        self, knowledge_id: str, limit: int = 500, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[EvidenceAssessment]:
        """Return the latest assessment event per source/evidence pair."""
        if not 1 <= limit <= 500:
            raise ValueError("Assessment limit must be between 1 and 500")
        if workspace_id is None:
            return []
        scope = ""
        params: list[object] = [knowledge_id]
        scope = " AND workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            MemoryStore._require_event_authorship_registry(connection)
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship:
                scope += """ AND EXISTS (
                    SELECT 1 FROM knowledge k
                    WHERE k.id = evidence_assessments.knowledge_id
                      AND k.workspace_id = evidence_assessments.workspace_id
                      AND (k.visibility != 'private' OR EXISTS (
                          SELECT 1 FROM resource_authorship a
                          WHERE a.resource_type = 'knowledge' AND a.resource_id = k.id
                            AND a.workspace_id = k.workspace_id
                            AND a.actor_kind = 'human' AND a.actor_id = ?
                      ))
                )"""
                params.append(principal_id)
            else:
                scope += " AND 0 = 1"
            params.append(limit)
            rows = connection.execute(
                f"""SELECT payload FROM (
                       SELECT payload, assessed_at,
                              ROW_NUMBER() OVER (
                                  PARTITION BY source_id,
                                      COALESCE(json_extract(payload, '$.evidence_id'), '')
                                  ORDER BY assessed_at DESC, id DESC
                              ) AS position
                       FROM evidence_assessments
                       WHERE knowledge_id = ?{scope}
                   ) WHERE position = 1
                   ORDER BY assessed_at DESC LIMIT ?""",
                params,
            ).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]
