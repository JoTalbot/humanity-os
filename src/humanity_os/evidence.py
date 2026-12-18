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
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> EvidenceAssessment:
        if workspace_id is None:
            raise ValueError("Evidence assessment creation requires an explicit workspace scope")
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                raise ValueError("Evidence assessment authorship registry is unavailable")
            parent = connection.execute(
                """SELECT k.visibility AS knowledge_visibility,
                          k.payload AS knowledge_payload,
                          author.visibility AS authorship_visibility,
                          author.actor_kind, author.actor_id
                   FROM knowledge k
                   JOIN resource_authorship author
                     ON author.resource_type = 'knowledge'
                    AND author.resource_id = k.id
                    AND author.workspace_id = k.workspace_id
                   WHERE k.id = ? AND k.workspace_id = ?""",
                (assessment.knowledge_id, workspace_id),
            ).fetchone()
            if parent is None:
                raise ValueError("Evidence assessment parent is unavailable in the selected workspace")
            knowledge = KnowledgeRecord.model_validate_json(parent["knowledge_payload"])
            declared_source_ids = {source.id for source in knowledge.sources}
            if assessment.source_id not in declared_source_ids:
                raise ValueError("Evidence assessment source is unavailable in the selected knowledge record")
            if assessment.evidence_id is not None and not any(
                evidence.id == assessment.evidence_id
                and evidence.source_id == assessment.source_id
                for evidence in knowledge.evidence
            ):
                raise ValueError("Evidence assessment evidence is unavailable for the selected source")
            parent_is_private = (
                parent["knowledge_visibility"] == "private"
                or parent["authorship_visibility"] == "personal_private"
            )
            if parent_is_private and not (
                actor_id is not None
                and parent["actor_kind"] == "human"
                and parent["actor_id"] == actor_id
            ):
                raise ValueError("Evidence assessment parent is unavailable in the selected workspace")
            authorship_visibility = "personal_private" if parent_is_private else "workspace"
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
                visibility=authorship_visibility, created_at=assessment.assessed_at.isoformat(),
            )
        return assessment

    def list_for_knowledge(
        self, knowledge_id: str, limit: int = 100, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[EvidenceAssessment]:
        if workspace_id is None:
            raise ValueError("Evidence assessment reads require an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        sql = """SELECT e.payload FROM evidence_assessments e
                   JOIN knowledge k ON k.id = e.knowledge_id AND k.workspace_id = e.workspace_id
                   WHERE e.knowledge_id = ? AND e.workspace_id = ?
                     AND (k.visibility != 'private' OR (
                         ? IS NOT NULL AND EXISTS (
                             SELECT 1 FROM resource_authorship author
                             WHERE author.resource_type = 'knowledge'
                               AND author.resource_id = k.id
                               AND author.workspace_id = k.workspace_id
                               AND author.actor_kind = 'human'
                               AND author.actor_id = ?
                         )
                     ))
                     AND EXISTS (
                         SELECT 1 FROM resource_authorship knowledge_author
                         WHERE knowledge_author.resource_type = 'knowledge'
                           AND knowledge_author.resource_id = k.id
                           AND knowledge_author.workspace_id = k.workspace_id
                           AND (knowledge_author.visibility = 'workspace' OR (
                               knowledge_author.visibility = 'personal_private'
                               AND knowledge_author.actor_kind = 'human'
                               AND knowledge_author.actor_id = ?
                           ))
                     )
                     AND EXISTS (
                         SELECT 1 FROM resource_authorship assessment_author
                         WHERE assessment_author.resource_type = 'evidence_assessments'
                           AND assessment_author.resource_id = e.id
                           AND assessment_author.workspace_id = e.workspace_id
                           AND (assessment_author.visibility = 'workspace' OR (
                               assessment_author.visibility = 'personal_private'
                               AND assessment_author.actor_kind = 'human'
                               AND assessment_author.actor_id = ?
                           ))
                     )"""
        params: list[object] = [knowledge_id, workspace_id, principal_id, principal_id, principal_id, principal_id]
        sql += " ORDER BY e.assessed_at DESC, e.id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                return []
            rows = connection.execute(sql, params).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            EvidenceAssessment.model_validate_json(payload)


    def latest_for_knowledge(
        self, knowledge_id: str, limit: int = 500, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[EvidenceAssessment]:
        """Return the latest visible assessment event per source/evidence pair."""
        if workspace_id is None:
            raise ValueError("Evidence assessment reads require an explicit workspace scope")
        if not 1 <= limit <= 500:
            raise ValueError("Assessment limit must be between 1 and 500")
        scope = """ AND e.workspace_id = ?
                    AND (k.visibility != 'private' OR (
                        ? IS NOT NULL AND EXISTS (
                            SELECT 1 FROM resource_authorship author
                            WHERE author.resource_type = 'knowledge'
                              AND author.resource_id = k.id
                              AND author.workspace_id = k.workspace_id
                              AND author.actor_kind = 'human'
                              AND author.actor_id = ?
                        )
                    ))
                    AND EXISTS (
                        SELECT 1 FROM resource_authorship knowledge_author
                        WHERE knowledge_author.resource_type = 'knowledge'
                          AND knowledge_author.resource_id = k.id
                          AND knowledge_author.workspace_id = k.workspace_id
                          AND (knowledge_author.visibility = 'workspace' OR (
                              knowledge_author.visibility = 'personal_private'
                              AND knowledge_author.actor_kind = 'human'
                              AND knowledge_author.actor_id = ?
                          ))
                    )
                    AND EXISTS (
                        SELECT 1 FROM resource_authorship assessment_author
                        WHERE assessment_author.resource_type = 'evidence_assessments'
                          AND assessment_author.resource_id = e.id
                          AND assessment_author.workspace_id = e.workspace_id
                          AND (assessment_author.visibility = 'workspace' OR (
                              assessment_author.visibility = 'personal_private'
                              AND assessment_author.actor_kind = 'human'
                              AND assessment_author.actor_id = ?
                          ))
                    )"""
        params: list[object] = [knowledge_id, workspace_id, principal_id, principal_id, principal_id, principal_id, limit]
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                return []
            rows = connection.execute(
                f"""SELECT payload FROM (
                       SELECT e.payload, e.assessed_at,
                              ROW_NUMBER() OVER (
                                  PARTITION BY e.source_id,
                                      COALESCE(json_extract(e.payload, '$.evidence_id'), '')
                                  ORDER BY e.assessed_at DESC, e.id DESC
                              ) AS position
                       FROM evidence_assessments e
                       JOIN knowledge k ON k.id = e.knowledge_id AND k.workspace_id = e.workspace_id
                       WHERE e.knowledge_id = ?{scope}
                   ) WHERE position = 1
                   ORDER BY assessed_at DESC LIMIT ?""",
                params,
            ).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]