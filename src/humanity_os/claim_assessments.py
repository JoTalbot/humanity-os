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
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimAssessment:
        if workspace_id is None:
            raise ValueError("Claim assessment creation requires an explicit workspace")
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                raise ValueError("Resource authorship registry is required")
            parent = connection.execute(
                """SELECT claims.workspace_id, knowledge.visibility,
                          EXISTS (
                              SELECT 1 FROM resource_authorship AS authorship
                              WHERE authorship.resource_type = 'knowledge'
                                AND authorship.resource_id = knowledge.id
                                AND authorship.workspace_id = knowledge.workspace_id
                                AND authorship.actor_kind = 'human'
                                AND authorship.actor_id = ?
                          ) AS authored_by_actor
                   FROM claims
                   JOIN knowledge
                     ON knowledge.id = claims.knowledge_id
                    AND knowledge.workspace_id = claims.workspace_id
                   WHERE claims.id = ?""",
                (actor_id, assessment.claim_id),
            ).fetchone()
            if parent is None or parent["workspace_id"] != workspace_id:
                raise ValueError("Assessed claim must belong to the selected workspace")
            private_parent = parent["visibility"] == "private"
            if private_parent and (actor_id is None or not parent["authored_by_actor"]):
                raise ValueError("Private knowledge is not authored by this principal")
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
                visibility="personal_private" if private_parent else "workspace",
                created_at=assessment.assessed_at.isoformat(),
            )
        return assessment

    def list_for_claim(
        self, claim_id: str, limit: int = 100, *,
        workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> list[ClaimAssessment]:
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        if workspace_id is None or principal_id is None:
            return []
        sql = (
            "SELECT assessment.payload FROM claim_assessments AS assessment "
            "JOIN claims AS parent ON parent.id = assessment.claim_id "
            "JOIN knowledge AS source ON source.id = parent.knowledge_id "
            "AND source.workspace_id = parent.workspace_id "
            "WHERE assessment.claim_id = ? AND assessment.workspace_id = ? "
            "AND parent.workspace_id = assessment.workspace_id "
            "AND (source.visibility != 'private' OR EXISTS ("
            "SELECT 1 FROM resource_authorship AS authorship "
            "WHERE authorship.resource_type = 'knowledge' "
            "AND authorship.resource_id = source.id "
            "AND authorship.workspace_id = source.workspace_id "
            "AND authorship.actor_kind = 'human' AND authorship.actor_id = ?)) "
            "AND EXISTS (SELECT 1 FROM resource_authorship AS derived_authorship "
            "WHERE derived_authorship.resource_type = 'claim_assessments' "
            "AND derived_authorship.resource_id = assessment.id "
            "AND derived_authorship.workspace_id = assessment.workspace_id "
            "AND (derived_authorship.visibility != 'personal_private' OR "
            "(derived_authorship.actor_kind = 'human' AND derived_authorship.actor_id = ?))) "
            "ORDER BY assessment.assessed_at DESC, assessment.id DESC LIMIT ?"
        )
        params: list[object] = [claim_id, workspace_id, principal_id, principal_id, limit]
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                return []
            rows = connection.execute(sql, params).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    def latest_for_claims(
        self, claim_ids: list[str], *, workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> list[ClaimAssessment]:
        if not claim_ids or workspace_id is None or principal_id is None:
            return []
        placeholders = ",".join("?" for _ in claim_ids)
        params: list[object] = [*claim_ids, workspace_id]
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                return []
            rows = connection.execute(
                f"""SELECT payload FROM (
                        SELECT assessment.payload AS payload, assessment.claim_id,
                               ROW_NUMBER() OVER (
                                   PARTITION BY assessment.claim_id
                                   ORDER BY assessment.assessed_at DESC, assessment.id DESC
                               ) AS position
                        FROM claim_assessments AS assessment
                        JOIN claims AS parent ON parent.id = assessment.claim_id
                        JOIN knowledge AS source ON source.id = parent.knowledge_id
                                                AND source.workspace_id = parent.workspace_id
                        WHERE assessment.claim_id IN ({placeholders})
                          AND assessment.workspace_id = ?
                          AND parent.workspace_id = assessment.workspace_id
                          AND (source.visibility != 'private' OR EXISTS (
                              SELECT 1 FROM resource_authorship AS authorship
                              WHERE authorship.resource_type = 'knowledge'
                                AND authorship.resource_id = source.id
                                AND authorship.workspace_id = source.workspace_id
                                AND authorship.actor_kind = 'human'
                                AND authorship.actor_id = ?
                          ))
                          AND EXISTS (
                              SELECT 1 FROM resource_authorship AS derived_authorship
                              WHERE derived_authorship.resource_type = 'claim_assessments'
                                AND derived_authorship.resource_id = assessment.id
                                AND derived_authorship.workspace_id = assessment.workspace_id
                                AND (derived_authorship.visibility != 'personal_private' OR
                                    (derived_authorship.actor_kind = 'human'
                                     AND derived_authorship.actor_id = ?))
                          )
                    ) WHERE position = 1
                    ORDER BY claim_id""",
                [*params, principal_id, principal_id],
            ).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            ClaimAssessment.model_validate_json(payload)
