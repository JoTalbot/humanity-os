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
        with self._connect() as connection:
            parent = connection.execute(
                "SELECT workspace_id FROM claims WHERE id = ?", (assessment.claim_id,)
            ).fetchone()
            if parent is None or parent["workspace_id"] != workspace_id:
                raise ValueError("Claim assessment target is outside the requested workspace")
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
                visibility="workspace", created_at=assessment.assessed_at.isoformat(),
            )
        return assessment

    def list_for_claim(
        self, claim_id: str, limit: int = 100, *,
        workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> list[ClaimAssessment]:
        if workspace_id is None:
            return []
        if not 1 <= limit <= 100:
            raise ValueError("Assessment limit must be between 1 and 100")
        sql = "SELECT ca.payload FROM claim_assessments ca WHERE ca.claim_id = ?"
        params: list[object] = [claim_id]
        if workspace_id is not None:
            sql += " AND ca.workspace_id = ?"
            params.append(workspace_id)
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                # Without authorship metadata, private-source ownership cannot be
                # established. Fail closed for legacy/partially migrated databases.
                return []
            if principal_id is None:
                sql += """ AND EXISTS (
                    SELECT 1 FROM claims c
                    JOIN knowledge k ON k.id = c.knowledge_id
                    WHERE c.id = ca.claim_id AND c.workspace_id = ca.workspace_id
                      AND k.visibility IN ('shared', 'public')
                )"""
            else:
                sql += """ AND EXISTS (
                    SELECT 1 FROM claims c
                    JOIN knowledge k ON k.id = c.knowledge_id
                    WHERE c.id = ca.claim_id AND c.workspace_id = ca.workspace_id
                      AND (k.visibility IN ('shared', 'public') OR (
                          k.visibility = 'private' AND EXISTS (
                              SELECT 1 FROM resource_authorship a
                              WHERE a.resource_type = 'knowledge'
                                AND a.resource_id = k.id
                                AND a.workspace_id = k.workspace_id
                                AND a.actor_kind = 'human'
                                AND a.actor_id = ?
                          )
                      ))
                )"""
                params.append(principal_id)
            sql += " ORDER BY ca.assessed_at DESC, ca.id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    def latest_for_claims(
        self, claim_ids: list[str], *, workspace_id: str | None = None,
        principal_id: str | None = None,
    ) -> list[ClaimAssessment]:
        if not claim_ids or workspace_id is None:
            return []
        placeholders = ",".join("?" for _ in claim_ids)
        scope = ""
        params: list[object] = [*claim_ids]
        if workspace_id is not None:
            scope += " AND ca.workspace_id = ?"
            params.append(workspace_id)
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                # Without authorship metadata, private-source ownership cannot be
                # established. Fail closed rather than returning unverifiable rows.
                return []
            if principal_id is None:
                scope += """ AND EXISTS (
                    SELECT 1 FROM claims c
                    JOIN knowledge k ON k.id = c.knowledge_id
                    WHERE c.id = ca.claim_id AND c.workspace_id = ca.workspace_id
                      AND k.visibility IN ('shared', 'public')
                )"""
            else:
                scope += """ AND EXISTS (
                    SELECT 1 FROM claims c
                    JOIN knowledge k ON k.id = c.knowledge_id
                    WHERE c.id = ca.claim_id AND c.workspace_id = ca.workspace_id
                      AND (k.visibility IN ('shared', 'public') OR (
                          k.visibility = 'private' AND EXISTS (
                              SELECT 1 FROM resource_authorship a
                              WHERE a.resource_type = 'knowledge'
                                AND a.resource_id = k.id
                                AND a.workspace_id = k.workspace_id
                                AND a.actor_kind = 'human'
                                AND a.actor_id = ?
                          )
                      ))
                )"""
                params.append(principal_id)
            rows = connection.execute(
                f"""SELECT payload FROM (
                        SELECT ca.payload, ca.claim_id,
                               ROW_NUMBER() OVER (
                                   PARTITION BY ca.claim_id
                                   ORDER BY ca.assessed_at DESC, ca.id DESC
                               ) AS position
                        FROM claim_assessments ca
                        WHERE ca.claim_id IN ({placeholders}){scope}
                    ) WHERE position = 1
                    ORDER BY claim_id""",
                params,
            ).fetchall()
        return [ClaimAssessment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def verify_rows(rows: list[tuple[str]]) -> None:
        for (payload,) in rows:
            ClaimAssessment.model_validate_json(payload)
