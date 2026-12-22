"""Append-only claim graph persistence for the local HUMANITY OS prototype."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from humanity_os.models import ClaimNode, ClaimRelation
from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
)


class ClaimGraphStore:
    """Persists atomic claims and typed relations without inferring truth."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS claims (
                    id TEXT PRIMARY KEY,
                    knowledge_id TEXT NOT NULL REFERENCES knowledge(id),
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_claims_knowledge_time "
                "ON claims(knowledge_id, created_at DESC, id DESC)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS claim_relations (
                    id TEXT PRIMARY KEY,
                    source_claim_id TEXT NOT NULL REFERENCES claims(id),
                    target_claim_id TEXT NOT NULL REFERENCES claims(id),
                    relation TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                    UNIQUE(source_claim_id, target_claim_id, relation),
                    CHECK(source_claim_id <> target_claim_id)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_claim_relations_source "
                "ON claim_relations(source_claim_id, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_claim_relations_target "
                "ON claim_relations(target_claim_id, created_at DESC)"
            )
            for table in ("claims", "claim_relations"):
                connection.execute(
                    f"""CREATE TRIGGER IF NOT EXISTS {table}_no_update
                        BEFORE UPDATE ON {table}
                        BEGIN SELECT RAISE(ABORT, '{table} are append-only'); END"""
                )
                connection.execute(
                    f"""CREATE TRIGGER IF NOT EXISTS {table}_no_delete
                        BEFORE DELETE ON {table}
                        BEGIN SELECT RAISE(ABORT, '{table} are append-only'); END"""
                )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def create_claim(
        self, claim: ClaimNode, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimNode:
        if workspace_id is None:
            raise ValueError("Claim creation requires an explicit workspace scope")
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                raise RuntimeError("Claim authorship registry is required for writes")
            source = connection.execute(
                """SELECT k.visibility AS knowledge_visibility,
                          author.visibility AS authorship_visibility,
                          author.actor_kind, author.actor_id
                   FROM knowledge k
                   JOIN resource_authorship author
                     ON author.resource_type = 'knowledge'
                    AND author.resource_id = k.id
                    AND author.workspace_id = k.workspace_id
                   WHERE k.id = ? AND k.workspace_id = ?""",
                (claim.knowledge_id, workspace_id),
            ).fetchone()
            if source is None:
                raise ValueError("Claim source must belong to the selected workspace")
            source_is_private = (
                source["knowledge_visibility"] == "private"
                or source["authorship_visibility"] == "personal_private"
            )
            if source_is_private and not (
                actor_id is not None
                and source["actor_kind"] == "human"
                and source["actor_id"] == actor_id
            ):
                raise ValueError("Claim source must belong to the selected workspace and be visible to the principal")
            connection.execute(
                """INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id)
                   VALUES (?, ?, ?, ?, ?)""",
                (claim.id, claim.knowledge_id, claim.created_at.isoformat(),
                 claim.model_dump_json(), workspace_id),
            )
            recorded = record_resource_authorship(
                connection, resource_type="claims", resource_id=claim.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="personal_private" if source_is_private else "workspace",
                created_at=claim.created_at.isoformat(),
            )
            if not recorded:
                raise RuntimeError("Claim authorship registry is required for writes")
        return claim

    def get_claim(
        self, claim_id: str, *, workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimNode | None:
        if workspace_id is None:
            raise ValueError("Claim reads require an explicit workspace scope")
        clauses = ["c.id = ?"]
        params: list[object] = [claim_id]
        if workspace_id is not None:
            clauses.append("c.workspace_id = ?")
            params.append(workspace_id)
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                return None
            if has_authorship:
                clauses.append("""(
                    claim_author.visibility != 'personal_private'
                    OR (
                        ? IS NOT NULL AND claim_author.actor_kind = 'human'
                        AND claim_author.actor_id = ?
                    )
                )""")
                params.extend((principal_id, principal_id))
                clauses.append("""EXISTS (
                    SELECT 1 FROM knowledge k
                    JOIN resource_authorship ka
                      ON ka.resource_type = 'knowledge'
                     AND ka.resource_id = k.id
                     AND ka.workspace_id = k.workspace_id
                    WHERE k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                      AND (
                          (k.visibility != 'private' AND ka.visibility != 'personal_private')
                          OR (
                              ? IS NOT NULL
                              AND ka.actor_kind = 'human'
                              AND ka.actor_id = ?
                          )
                      )
                )""")
                params.extend((principal_id, principal_id))
            row = connection.execute(
                """SELECT c.payload FROM claims c
                   JOIN resource_authorship claim_author
                     ON claim_author.resource_type = 'claims'
                    AND claim_author.resource_id = c.id
                    AND claim_author.workspace_id = c.workspace_id
                   WHERE """ + " AND ".join(clauses), params
            ).fetchone()
        return ClaimNode.model_validate_json(row["payload"]) if row else None

    def list_claims(
        self, knowledge_id: str | None = None, limit: int = 100, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimNode]:
        if workspace_id is None:
            raise ValueError("Claim reads require an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Claim limit must be between 1 and 100")
        clauses: list[str] = []
        params: list[object] = []
        if knowledge_id is not None:
            clauses.append("c.knowledge_id = ?")
            params.append(knowledge_id)
        if workspace_id is not None:
            clauses.append("c.workspace_id = ?")
            params.append(workspace_id)
        sql = """SELECT c.payload FROM claims c
                 JOIN resource_authorship claim_author
                   ON claim_author.resource_type = 'claims'
                  AND claim_author.resource_id = c.id
                  AND claim_author.workspace_id = c.workspace_id"""
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                return []
            if has_authorship:
                clauses.append("""(
                    claim_author.visibility != 'personal_private'
                    OR (
                        ? IS NOT NULL AND claim_author.actor_kind = 'human'
                        AND claim_author.actor_id = ?
                    )
                )""")
                params.extend((principal_id, principal_id))
                clauses.append("""EXISTS (
                    SELECT 1 FROM knowledge k
                    JOIN resource_authorship ka
                      ON ka.resource_type = 'knowledge'
                     AND ka.resource_id = k.id
                     AND ka.workspace_id = k.workspace_id
                    WHERE k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                      AND (
                          (k.visibility != 'private' AND ka.visibility != 'personal_private')
                          OR (
                              ? IS NOT NULL
                              AND ka.actor_kind = 'human'
                              AND ka.actor_id = ?
                          )
                      )
                )""")
                params.extend((principal_id, principal_id))
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY c.created_at DESC, c.id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [ClaimNode.model_validate_json(row["payload"]) for row in rows]

    def create_relation(
        self, relation: ClaimRelation, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimRelation:
        if workspace_id is None:
            raise ValueError("Claim relation creation requires an explicit workspace scope")
        source_id, target_id = relation.source_claim_id, relation.target_claim_id
        if relation.relation in {"contradicts", "duplicates"} and target_id < source_id:
            relation = relation.model_copy(
                update={"source_claim_id": target_id, "target_claim_id": source_id}
            )
        with self._connect() as connection:
            # The cycle check and insert must share one reserved write
            # transaction. Otherwise two workers can validate opposite edges
            # against the same pre-insert graph and jointly create a cycle.
            connection.execute("BEGIN IMMEDIATE")
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                raise RuntimeError("Claim authorship registry is required for relation writes")
            endpoints = connection.execute(
                """SELECT c.id, k.visibility AS knowledge_visibility,
                          knowledge_author.visibility AS knowledge_authorship_visibility,
                          knowledge_author.actor_kind AS knowledge_actor_kind,
                          knowledge_author.actor_id AS knowledge_actor_id,
                          claim_author.visibility AS claim_authorship_visibility,
                          claim_author.actor_kind AS claim_actor_kind,
                          claim_author.actor_id AS claim_actor_id
                   FROM claims c
                   JOIN knowledge k
                     ON k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                   JOIN resource_authorship knowledge_author
                     ON knowledge_author.resource_type = 'knowledge'
                    AND knowledge_author.resource_id = k.id
                    AND knowledge_author.workspace_id = k.workspace_id
                   JOIN resource_authorship claim_author
                     ON claim_author.resource_type = 'claims'
                    AND claim_author.resource_id = c.id
                    AND claim_author.workspace_id = c.workspace_id
                   WHERE c.id IN (?, ?) AND c.workspace_id = ?""",
                (source_id, target_id, workspace_id),
            ).fetchall()
            if len(endpoints) != 2 or any(
                (
                    endpoint["knowledge_visibility"] == "private"
                    or endpoint["knowledge_authorship_visibility"] == "personal_private"
                )
                and not (
                    actor_id is not None
                    and endpoint["knowledge_actor_kind"] == "human"
                    and endpoint["knowledge_actor_id"] == actor_id
                )
                or (
                    endpoint["claim_authorship_visibility"] == "personal_private"
                    and not (
                        actor_id is not None
                        and endpoint["claim_actor_kind"] == "human"
                        and endpoint["claim_actor_id"] == actor_id
                    )
                )
                for endpoint in endpoints
            ):
                raise ValueError(
                    "Claim relation endpoints must belong to the selected workspace and be visible to the principal"
                )
            relation_visibility = (
                "personal_private"
                if any(
                    endpoint["knowledge_visibility"] == "private"
                    or endpoint["knowledge_authorship_visibility"] == "personal_private"
                    or endpoint["claim_authorship_visibility"] == "personal_private"
                    for endpoint in endpoints
                )
                else "workspace"
            )
            if relation.relation == "depends_on":
                cycle = connection.execute(
                    """WITH RECURSIVE reachable(claim_id) AS (
                           SELECT target_claim_id FROM claim_relations
                           WHERE source_claim_id = ? AND relation = 'depends_on'
                             AND workspace_id = ?
                           UNION
                           SELECT edge.target_claim_id
                           FROM claim_relations AS edge
                           JOIN reachable ON edge.source_claim_id = reachable.claim_id
                           WHERE edge.relation = 'depends_on'
                             AND edge.workspace_id = ?
                       )
                       SELECT 1 FROM reachable WHERE claim_id = ? LIMIT 1""",
                    (relation.target_claim_id, workspace_id, workspace_id, relation.source_claim_id),
                ).fetchone()
                if cycle is not None:
                    raise ValueError("Claim dependency relations cannot contain cycles")
            connection.execute(
                """INSERT INTO claim_relations(
                    id, source_claim_id, target_claim_id, relation, created_at, payload, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    relation.id,
                    relation.source_claim_id,
                    relation.target_claim_id,
                    relation.relation,
                    relation.created_at.isoformat(),
                    relation.model_dump_json(),
                    workspace_id,
                ),
            )
            recorded = record_resource_authorship(
                connection, resource_type="claim_relations", resource_id=relation.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility=relation_visibility, created_at=relation.created_at.isoformat(),
            )
            if not recorded:
                raise RuntimeError("Claim authorship registry is required for writes")
        return relation

    def list_relations(
        self, claim_id: str | None = None, limit: int = 100, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimRelation]:
        if workspace_id is None:
            raise ValueError("Claim relation reads require an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Claim relation limit must be between 1 and 100")
        clauses: list[str] = []
        params: list[object] = []
        if claim_id is not None:
            clauses.append("(r.source_claim_id = ? OR r.target_claim_id = ?)")
            params.extend((claim_id, claim_id))
        if workspace_id is not None:
            clauses.append("r.workspace_id = ?")
            params.append(workspace_id)
        sql = "SELECT r.payload FROM claim_relations r"
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                return []
            if has_authorship:
                visibility = """EXISTS (
                    SELECT 1 FROM knowledge k
                    JOIN resource_authorship ka
                      ON ka.resource_type = 'knowledge'
                     AND ka.resource_id = k.id
                     AND ka.workspace_id = k.workspace_id
                    WHERE k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                      AND (
                          (k.visibility != 'private' AND ka.visibility != 'personal_private')
                          OR (
                              ? IS NOT NULL
                              AND ka.actor_kind = 'human'
                              AND ka.actor_id = ?
                          )
                      )
                )"""
                private_author = """(
                    {alias}.visibility != 'personal_private'
                    OR (
                        ? IS NOT NULL AND {alias}.actor_kind = 'human'
                        AND {alias}.actor_id = ?
                    )
                )"""
                clauses.extend((
                    "source.workspace_id = r.workspace_id",
                    "target.workspace_id = r.workspace_id",
                    private_author.format(alias="relation_author"),
                    private_author.format(alias="source_claim_author"),
                    private_author.format(alias="target_claim_author"),
                    visibility.replace("c.", "source."),
                    visibility.replace("c.", "target."),
                ))
                params.extend((
                    principal_id, principal_id,
                    principal_id, principal_id,
                    principal_id, principal_id,
                    principal_id, principal_id,
                    principal_id, principal_id,
                ))
                sql += (
                    " JOIN resource_authorship relation_author"
                    " ON relation_author.resource_type = 'claim_relations'"
                    " AND relation_author.resource_id = r.id"
                    " AND relation_author.workspace_id = r.workspace_id"
                    " JOIN claims source ON source.id = r.source_claim_id"
                    " JOIN resource_authorship source_claim_author"
                    " ON source_claim_author.resource_type = 'claims'"
                    " AND source_claim_author.resource_id = source.id"
                    " AND source_claim_author.workspace_id = source.workspace_id"
                    " JOIN claims target ON target.id = r.target_claim_id"
                    " JOIN resource_authorship target_claim_author"
                    " ON target_claim_author.resource_type = 'claims'"
                    " AND target_claim_author.resource_id = target.id"
                    " AND target_claim_author.workspace_id = target.workspace_id"
                )
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY r.created_at DESC, r.id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [ClaimRelation.model_validate_json(row["payload"]) for row in rows]
