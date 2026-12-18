"""Append-only human-reviewed epistemic assessments for claim nodes."""
from __future__ import annotations

import sqlite3
from pathlib import Path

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
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimAssessment:
        if workspace_id is None:
            raise ValueError("Claim assessment creation requires an explicit workspace scope")
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                raise ValueError("Claim assessment authorship registry is unavailable")
            parent = connection.execute(
                """SELECT k.visibility AS knowledge_visibility,
                          knowledge_author.visibility AS knowledge_authorship_visibility,
                          knowledge_author.actor_kind AS knowledge_actor_kind,
                          knowledge_author.actor_id AS knowledge_actor_id,
                          claim_author.visibility AS claim_authorship_visibility,
                          claim_author.actor_kind AS claim_actor_kind,
                          claim_author.actor_id AS claim_actor_id
                   FROM claims c
                   JOIN knowledge k ON k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                   JOIN resource_authorship knowledge_author
                     ON knowledge_author.resource_type = 'knowledge'
                    AND knowledge_author.resource_id = k.id
                    AND knowledge_author.workspace_id = k.workspace_id
                   JOIN resource_authorship claim_author
                     ON claim_author.resource_type = 'claims'
                    AND claim_author.resource_id = c.id
                    AND claim_author.workspace_id = c.workspace_id
                   WHERE c.id = ? AND c.workspace_id = ?""",
                (assessment.claim_id, workspace_id),
            ).fetchone()
            if parent is None:
                raise ValueError("Claim assessment parent is unavailable in the selected workspace")
            knowledge_is_private = (
                parent["knowledge_visibility"] == "private"
                or parent["knowledge_authorship_visibility"] == "personal_private"
            )
            claim_is_private = parent["claim_authorship_visibility"] == "personal_private"
            if knowledge_is_private and not (
                actor_id is not None
                and parent["knowledge_actor_kind"] == "human"
                and parent["knowledge_actor_id"] == actor_id
            ):
                raise ValueError("Claim assessment parent is unavailable in the selected workspace")
            if claim_is_private and not (
                actor_id is not None
                and parent["claim_actor_kind"] == "human"
                and parent["claim_actor_id"] == actor_id
            ):
                raise ValueError("Claim assessment parent is unavailable in the selected workspace")
            authorship_visibility = (
                "personal_private" if knowledge_is_private or claim_is_private else "workspace"
            )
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
            record_resource_authorship(
                connection, resource_type="claim_assessments", resource_id=assessment.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility=authorship_visibility, created_at=assessment.assessed_at.isoformat(),
            )
        return assessment

    def list_for_claim(
        self, claim_id: str, limit: int = 100, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimAssessment]:
        if workspace_id is None:
            raise ValueError("Claim assessment reads require an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        sql = """SELECT a.payload FROM claim_assessments a
                 JOIN claims c ON c.id = a.claim_id AND c.workspace_id = a.workspace_id
                 JOIN knowledge k ON k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                 WHERE a.claim_id = ? AND a.workspace_id = ?
                   AND EXISTS (
                       SELECT 1 FROM resource_authorship author
                       WHERE author.resource_type = 'knowledge'
                         AND author.resource_id = k.id
                         AND author.workspace_id = k.workspace_id
                         AND (
                             (k.visibility != 'private' AND author.visibility != 'personal_private')
                             OR (
                                 ? IS NOT NULL AND author.actor_kind = 'human'
                                 AND author.actor_id = ?
                             )
                         )
                   )
                   AND EXISTS (
                       SELECT 1 FROM resource_authorship claim_author
                       WHERE claim_author.resource_type = 'claims'
                         AND claim_author.resource_id = c.id
                         AND claim_author.workspace_id = c.workspace_id
                         AND (
                             claim_author.visibility = 'workspace'
                             OR (
                                 claim_author.visibility = 'personal_private'
                                 AND ? IS NOT NULL
                                 AND claim_author.actor_kind = 'human'
                                 AND claim_author.actor_id = ?
                             )
                         )
                   )
                   AND EXISTS (
                       SELECT 1 FROM resource_authorship assessment_author
                       WHERE assessment_author.resource_type = 'claim_assessments'
                         AND assessment_author.resource_id = a.id
                         AND assessment_author.workspace_id = a.workspace_id
                         AND (assessment_author.visibility = 'workspace' OR (
                             assessment_author.visibility = 'personal_private'
                             AND assessment_author.actor_kind = 'human'
                             AND assessment_author.actor_id = ?
                         ))
                   )"""
        params: list[object] = [
            claim_id, workspace_id,
            principal_id, principal_id,
            principal_id, principal_id,
            principal_id,
        ]
        sql += " ORDER BY a.assessed_at DESC, a.id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                return []
            rows = connection.execute(sql, params).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    def latest_for_claims(
        self, claim_ids: list[str], *, workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimAssessment]:
        if workspace_id is None:
            raise ValueError("Claim assessment reads require an explicit workspace scope")
        if not claim_ids:
            return []
        placeholders = ",".join("?" for _ in claim_ids)
        params: list[object] = [
            *claim_ids, workspace_id,
            principal_id, principal_id,
            principal_id, principal_id,
            principal_id,
        ]
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                return []
            rows = connection.execute(
                f"""SELECT payload FROM (
                        SELECT a.payload, a.claim_id,
                               ROW_NUMBER() OVER (
                                   PARTITION BY a.claim_id
                                   ORDER BY a.assessed_at DESC, a.id DESC
                               ) AS position
                        FROM claim_assessments a
                        JOIN claims c ON c.id = a.claim_id AND c.workspace_id = a.workspace_id
                        JOIN knowledge k ON k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                        WHERE a.claim_id IN ({placeholders}) AND a.workspace_id = ?
                          AND EXISTS (
                              SELECT 1 FROM resource_authorship author
                              WHERE author.resource_type = 'knowledge'
                                AND author.resource_id = k.id
                                AND author.workspace_id = k.workspace_id
                                AND (
                                    (k.visibility != 'private' AND author.visibility != 'personal_private')
                                    OR (
                                        ? IS NOT NULL AND author.actor_kind = 'human'
                                        AND author.actor_id = ?
                                    )
                                )
                          )
                          AND EXISTS (
                              SELECT 1 FROM resource_authorship claim_author
                              WHERE claim_author.resource_type = 'claims'
                                AND claim_author.resource_id = c.id
                                AND claim_author.workspace_id = c.workspace_id
                                AND (
                                    claim_author.visibility = 'workspace'
                                    OR (
                                        claim_author.visibility = 'personal_private'
                                        AND ? IS NOT NULL
                                        AND claim_author.actor_kind = 'human'
                                        AND claim_author.actor_id = ?
                                    )
                                )
                          )
                          AND EXISTS (
                              SELECT 1 FROM resource_authorship assessment_author
                              WHERE assessment_author.resource_type = 'claim_assessments'
                                AND assessment_author.resource_id = a.id
                                AND assessment_author.workspace_id = a.workspace_id
                                AND (assessment_author.visibility = 'workspace' OR (
                                    assessment_author.visibility = 'personal_private'
                                    AND assessment_author.actor_kind = 'human'
                                    AND assessment_author.actor_id = ?
                                ))
                          )
                    ) WHERE position = 1
                    ORDER BY claim_id""",
                params,
            ).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            ClaimAssessment.model_validate_json(payload)