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
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> EvidenceAssessment:
        if workspace_id is None:
            raise ValueError("Evidence assessment creation requires an explicit workspace")
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                raise ValueError("Resource authorship registry is required")
            parent = connection.execute(
                """SELECT knowledge.workspace_id, knowledge.visibility,
                          EXISTS (
                              SELECT 1 FROM resource_authorship AS authorship
                              WHERE authorship.resource_type = 'knowledge'
                                AND authorship.resource_id = knowledge.id
                                AND authorship.workspace_id = knowledge.workspace_id
                                AND authorship.actor_kind = 'human'
                                AND authorship.actor_id = ?
                          ) AS authored_by_actor
                   FROM knowledge WHERE knowledge.id = ?""",
                (actor_id, assessment.knowledge_id),
            ).fetchone()
            if parent is None or parent["workspace_id"] != workspace_id:
                raise ValueError("Assessed knowledge must belong to the selected workspace")
            private_parent = parent["visibility"] == "private"
            if private_parent and (actor_id is None or not parent["authored_by_actor"]):
                raise ValueError("Private knowledge is not authored by this principal")
            connection.execute(
                """INSERT INTO evidence_assessments(
                       id, knowledge_id, source_id, assessed_at, payload, workspace_id
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    assessment.id, assessment.knowledge_id, assessment.source_id,
                    assessment.assessed_at.isoformat(), assessment.model_dump_json(),
                    workspace_id,
                ),
            )
            record_resource_authorship(
                connection, resource_type="evidence_assessments", resource_id=assessment.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="personal_private" if private_parent else "workspace",
                created_at=assessment.assessed_at.isoformat(),
            )
        return assessment

    def list_for_knowledge(
        self, knowledge_id: str, limit: int = 100, *,
        workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> list[EvidenceAssessment]:
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        if workspace_id is None or principal_id is None:
            return []
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                return []
            rows = connection.execute(
                """SELECT assessment.payload
                   FROM evidence_assessments AS assessment
                   JOIN knowledge AS parent
                     ON parent.id = assessment.knowledge_id
                    AND parent.workspace_id = assessment.workspace_id
                   WHERE assessment.knowledge_id = ?
                     AND assessment.workspace_id = ?
                     AND (parent.visibility != 'private' OR EXISTS (
                         SELECT 1 FROM resource_authorship AS authorship
                         WHERE authorship.resource_type = 'knowledge'
                           AND authorship.resource_id = parent.id
                           AND authorship.workspace_id = parent.workspace_id
                           AND authorship.actor_kind = 'human'
                           AND authorship.actor_id = ?
                     ))
                     AND EXISTS (
                         SELECT 1 FROM resource_authorship AS derived_authorship
                         WHERE derived_authorship.resource_type = 'evidence_assessments'
                           AND derived_authorship.resource_id = assessment.id
                           AND derived_authorship.workspace_id = assessment.workspace_id
                           AND (derived_authorship.visibility != 'personal_private' OR
                               (derived_authorship.actor_kind = 'human'
                                AND derived_authorship.actor_id = ?))
                     )
                   ORDER BY assessment.assessed_at DESC, assessment.id DESC
                   LIMIT ?""",
                (knowledge_id, workspace_id, principal_id, principal_id, limit),
            ).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            EvidenceAssessment.model_validate_json(payload)


    def latest_for_knowledge(
        self, knowledge_id: str, limit: int = 500, *,
        workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> list[EvidenceAssessment]:
        """Return the latest authorized assessment per source/evidence pair."""
        if not 1 <= limit <= 500:
            raise ValueError("Assessment limit must be between 1 and 500")
        if workspace_id is None or principal_id is None:
            return []
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                return []
            rows = connection.execute(
                """SELECT payload FROM (
                       SELECT assessment.payload AS payload,
                              assessment.assessed_at AS assessed_at,
                              ROW_NUMBER() OVER (
                                  PARTITION BY assessment.source_id,
                                      COALESCE(json_extract(assessment.payload, '$.evidence_id'), '')
                                  ORDER BY assessment.assessed_at DESC, assessment.id DESC
                              ) AS position
                       FROM evidence_assessments AS assessment
                       JOIN knowledge AS parent
                         ON parent.id = assessment.knowledge_id
                        AND parent.workspace_id = assessment.workspace_id
                       WHERE assessment.knowledge_id = ?
                         AND assessment.workspace_id = ?
                         AND (parent.visibility != 'private' OR EXISTS (
                             SELECT 1 FROM resource_authorship AS authorship
                             WHERE authorship.resource_type = 'knowledge'
                               AND authorship.resource_id = parent.id
                               AND authorship.workspace_id = parent.workspace_id
                               AND authorship.actor_kind = 'human'
                               AND authorship.actor_id = ?
                         ))
                         AND EXISTS (
                             SELECT 1 FROM resource_authorship AS derived_authorship
                             WHERE derived_authorship.resource_type = 'evidence_assessments'
                               AND derived_authorship.resource_id = assessment.id
                               AND derived_authorship.workspace_id = assessment.workspace_id
                               AND (derived_authorship.visibility != 'personal_private' OR
                                   (derived_authorship.actor_kind = 'human'
                                    AND derived_authorship.actor_id = ?))
                         )
                   ) WHERE position = 1
                   ORDER BY assessed_at DESC LIMIT ?""",
                (knowledge_id, workspace_id, principal_id, principal_id, limit),
            ).fetchall()
        return [EvidenceAssessment.model_validate_json(row["payload"]) for row in rows]
