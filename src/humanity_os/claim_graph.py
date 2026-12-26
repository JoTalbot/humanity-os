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
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimNode:
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                raise PermissionError(
                    "Cannot create claims without resource authorship metadata"
                )
            parent = connection.execute(
                """SELECT k.visibility, a.actor_id AS author_id
                   FROM knowledge k
                   LEFT JOIN resource_authorship a
                     ON a.resource_type = 'knowledge' AND a.resource_id = k.id
                    AND a.workspace_id = k.workspace_id
                    AND a.actor_kind = 'human'
                   WHERE k.id = ? AND k.workspace_id = ?""",
                (claim.knowledge_id, workspace_id),
            ).fetchone()
            if parent is None:
                raise ValueError("Claim knowledge record must belong to the same workspace")
            if parent["visibility"] == "private" and (
                actor_id is None or parent["author_id"] != actor_id
            ):
                raise PermissionError("Private knowledge claims are visible only to their author")
            connection.execute(
                """INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id)
                   VALUES (?, ?, ?, ?, ?)""",
                (claim.id, claim.knowledge_id, claim.created_at.isoformat(),
                 claim.model_dump_json(), workspace_id),
            )
            record_resource_authorship(
                connection, resource_type="claims", resource_id=claim.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="workspace", created_at=claim.created_at.isoformat(),
            )
        return claim

    def get_claim(
        self, claim_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> ClaimNode | None:
        if workspace_id is None:
            return None
        clauses = ["c.id = ?"]
        params: list[object] = [claim_id]
        clauses.append("c.workspace_id = ?")
        params.append(workspace_id)
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                clauses.append("""EXISTS (
                    SELECT 1 FROM resource_authorship claim_authorship
                    WHERE claim_authorship.resource_type = 'claims'
                      AND claim_authorship.resource_id = c.id
                      AND claim_authorship.workspace_id = c.workspace_id
                )""")
                clauses.append("""EXISTS (
                    SELECT 1 FROM knowledge k
                    WHERE k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                      AND (k.visibility != 'private' OR EXISTS (
                          SELECT 1 FROM resource_authorship a
                          WHERE a.resource_type = 'knowledge'
                            AND a.resource_id = k.id
                            AND a.workspace_id = k.workspace_id
                            AND a.actor_kind = 'human'
                            AND a.actor_id = ?
                      ))
                )""")
                params.append(principal_id)
            else:
                clauses.append("0 = 1")
            row = connection.execute(
                "SELECT c.payload FROM claims c WHERE " + " AND ".join(clauses), params
            ).fetchone()
        return ClaimNode.model_validate_json(row["payload"]) if row else None

    def list_claims(
        self, knowledge_id: str | None = None, limit: int = 100, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimNode]:
        if workspace_id is None:
            return []
        if not 1 <= limit <= 100:
            raise ValueError("Claim limit must be between 1 and 100")
        clauses: list[str] = []
        params: list[object] = []
        if knowledge_id is not None:
            clauses.append("c.knowledge_id = ?")
            params.append(knowledge_id)
        clauses.append("c.workspace_id = ?")
        params.append(workspace_id)
        sql = "SELECT c.payload FROM claims c"
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                clauses.append("""EXISTS (
                    SELECT 1 FROM resource_authorship claim_authorship
                    WHERE claim_authorship.resource_type = 'claims'
                      AND claim_authorship.resource_id = c.id
                      AND claim_authorship.workspace_id = c.workspace_id
                )""")
                clauses.append("""EXISTS (
                    SELECT 1 FROM knowledge k
                    WHERE k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                      AND (k.visibility != 'private' OR EXISTS (
                          SELECT 1 FROM resource_authorship a
                          WHERE a.resource_type = 'knowledge'
                            AND a.resource_id = k.id
                            AND a.workspace_id = k.workspace_id
                            AND a.actor_kind = 'human'
                            AND a.actor_id = ?
                      ))
                )""")
                params.append(principal_id)
            else:
                clauses.append("0 = 1")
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
            raise PermissionError("An explicit workspace is required to create claim relations")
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
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if not has_authorship:
                has_workspace_schema = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                    "AND name = 'schema_migrations'"
                ).fetchone() is not None
                if has_workspace_schema:
                    raise PermissionError(
                        "Cannot create claim relations without resource authorship metadata"
                    )
            scoped_claims = connection.execute(
                """SELECT COUNT(*) FROM claims
                   WHERE id IN (?, ?) AND workspace_id = ?""",
                (source_id, target_id, workspace_id),
            ).fetchone()[0]
            if scoped_claims == 0:
                raise ValueError("Both related claims must belong to the same workspace")
            if has_authorship:
                inaccessible = connection.execute(
                    """SELECT COUNT(*)
                       FROM claims c
                       JOIN knowledge k
                         ON k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                       LEFT JOIN resource_authorship a
                         ON a.resource_type = 'knowledge' AND a.resource_id = k.id
                        AND a.workspace_id = k.workspace_id
                       WHERE c.id IN (?, ?) AND c.workspace_id = ?
                         AND k.visibility = 'private'
                         AND (a.actor_kind != 'human' OR a.actor_id IS NULL
                              OR a.actor_id != ?)""",
                    (source_id, target_id, workspace_id, actor_id),
                ).fetchone()[0]
                if inaccessible:
                    raise PermissionError(
                        "Private knowledge claims can be related only by their author"
                    )
            else:
                private_endpoints = connection.execute(
                    """SELECT COUNT(*) FROM claims c
                       JOIN knowledge k
                         ON k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                       WHERE c.id IN (?, ?) AND c.workspace_id = ?
                         AND k.visibility = 'private'""",
                    (source_id, target_id, workspace_id),
                ).fetchone()[0]
                if private_endpoints:
                    raise PermissionError(
                        "Cannot authorize private claim relations without authorship metadata"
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
            record_resource_authorship(
                connection, resource_type="claim_relations", resource_id=relation.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="workspace", created_at=relation.created_at.isoformat(),
            )
        return relation

    def list_relations(
        self, claim_id: str | None = None, limit: int = 100, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[ClaimRelation]:
        if workspace_id is None:
            return []
        if not 1 <= limit <= 100:
            raise ValueError("Claim relation limit must be between 1 and 100")
        clauses: list[str] = []
        params: list[object] = []
        if claim_id is not None:
            clauses.append("(r.source_claim_id = ? OR r.target_claim_id = ?)")
            params.extend((claim_id, claim_id))
        clauses.append("r.workspace_id = ?")
        params.append(workspace_id)
        sql = "SELECT r.payload FROM claim_relations r"
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                visibility = """EXISTS (
                    SELECT 1 FROM knowledge k
                    WHERE k.id = c.knowledge_id AND k.workspace_id = c.workspace_id
                      AND (k.visibility != 'private' OR EXISTS (
                          SELECT 1 FROM resource_authorship a
                          WHERE a.resource_type = 'knowledge'
                            AND a.resource_id = k.id
                            AND a.workspace_id = k.workspace_id
                            AND a.actor_kind = 'human'
                            AND a.actor_id = ?
                      ))
                )"""
                clauses.append("""EXISTS (
                    SELECT 1 FROM resource_authorship relation_authorship
                    WHERE relation_authorship.resource_type = 'claim_relations'
                      AND relation_authorship.resource_id = r.id
                      AND relation_authorship.workspace_id = r.workspace_id
                )""")
                clauses.extend((
                    visibility.replace("c.", "source."),
                    visibility.replace("c.", "target."),
                ))
                params.extend((principal_id, principal_id))
                sql += (
                    " JOIN claims source ON source.id = r.source_claim_id"
                    " JOIN claims target ON target.id = r.target_claim_id"
                )
            else:
                clauses.append("0 = 1")
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY r.created_at DESC, r.id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [ClaimRelation.model_validate_json(row["payload"]) for row in rows]
