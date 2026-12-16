"""Append-only persistence for human-reviewed evidence assessments."""
from __future__ import annotations

import sqlite3
from pathlib import Path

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
            record_resource_authorship(
                connection, resource_type="evidence_assessments", resource_id=assessment.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="workspace", created_at=assessment.assessed_at.isoformat(),
            )
        return assessment

    def list_for_knowledge(
        self, knowledge_id: str, limit: int = 100, *,
        workspace_id: str | None = None,
    ) -> list[EvidenceAssessment]:
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        sql = (
            "SELECT assessment.payload FROM evidence_assessments AS assessment "
            "JOIN knowledge AS parent ON parent.id = assessment.knowledge_id "
            "AND parent.workspace_id = assessment.workspace_id "
            "WHERE assessment.knowledge_id = ?"
        )
        params: list[object] = [knowledge_id]
        if workspace_id is not None:
            sql += " AND assessment.workspace_id = ?"
            params.append(workspace_id)
        sql += " ORDER BY assessment.assessed_at DESC, assessment.id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            EvidenceAssessment.model_validate_json(payload)


    def latest_for_knowledge(
        self, knowledge_id: str, limit: int = 500, *,
        workspace_id: str | None = None,
    ) -> list[EvidenceAssessment]:
        """Return the latest assessment event per source/evidence pair."""
        if not 1 <= limit <= 500:
            raise ValueError("Assessment limit must be between 1 and 500")
        scope = ""
        params: list[object] = [knowledge_id]
        if workspace_id is not None:
            scope = " AND assessment.workspace_id = ?"
            params.append(workspace_id)
        params.append(limit)
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT payload FROM (
                       SELECT assessment.payload AS payload, assessment.assessed_at,
                              ROW_NUMBER() OVER (
                                  PARTITION BY assessment.source_id,
                                      COALESCE(json_extract(assessment.payload, '$.evidence_id'), '')
                                  ORDER BY assessment.assessed_at DESC, assessment.id DESC
                              ) AS position
                       FROM evidence_assessments AS assessment
                       JOIN knowledge AS parent ON parent.id = assessment.knowledge_id
                         AND parent.workspace_id = assessment.workspace_id
                       WHERE assessment.knowledge_id = ?{scope}
                   ) WHERE position = 1
                   ORDER BY assessed_at DESC LIMIT ?""",
                params,
            ).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]
