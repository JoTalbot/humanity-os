"""Append-only persistence for human-reviewed evidence assessments."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from humanity_os.models import EvidenceAssessment, KnowledgeRecord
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
            knowledge_row = connection.execute(
                "SELECT payload FROM knowledge WHERE id = ? AND workspace_id = ?",
                (assessment.knowledge_id, workspace_id),
            ).fetchone()
            if knowledge_row is None:
                raise ValueError("Assessment knowledge must belong to the requested workspace")
            knowledge = KnowledgeRecord.model_validate_json(knowledge_row["payload"])
            source_ids = {source.id for source in knowledge.sources}
            if assessment.source_id not in source_ids:
                raise ValueError("Assessment source must belong to the referenced knowledge record")
            if assessment.evidence_id is not None and not any(
                evidence.id == assessment.evidence_id
                and evidence.source_id == assessment.source_id
                for evidence in knowledge.evidence
            ):
                raise ValueError("Assessment evidence must belong to the referenced source")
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
        if workspace_id is None:
            return []
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        sql = """SELECT payload FROM evidence_assessments
                   WHERE knowledge_id = ? AND workspace_id = ?"""
        params: list[object] = [knowledge_id, workspace_id]
        sql += " ORDER BY assessed_at DESC, id DESC LIMIT ?"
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
        if workspace_id is None:
            return []
        if not 1 <= limit <= 500:
            raise ValueError("Assessment limit must be between 1 and 500")
        scope = " AND workspace_id = ?"
        params: list[object] = [knowledge_id, workspace_id]
        params.append(limit)
        with self._connect() as connection:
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
