#!/usr/bin/env python3
"""Production-shaped probe for batching ClaimGraphStore.list_relations reads.

Compares the current per-claim query semantics (including workspace, both-endpoint
visibility, ordering and per-claim LIMIT) with a bounded window-function batch.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sqlite3
import statistics
import time

LIMIT = 100
WORKSPACE = "workspace-a"
PRINCIPAL = "principal-a"


def percentile(values: list[float], p: float) -> float:
    return sorted(values)[max(0, math.ceil(p * len(values)) - 1)]


def fixture(claim_count: int, edge_count: int, seed: int = 17) -> tuple[sqlite3.Connection, list[str]]:
    rng = random.Random(seed)
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE knowledge (
            id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, visibility TEXT NOT NULL
        );
        CREATE TABLE claims (
            id TEXT PRIMARY KEY, knowledge_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL, payload TEXT NOT NULL
        );
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL, actor_kind TEXT NOT NULL, actor_id TEXT,
            visibility TEXT NOT NULL,
            PRIMARY KEY(resource_type, resource_id)
        );
        CREATE INDEX idx_resource_authorship_scope
          ON resource_authorship(workspace_id, actor_kind, actor_id, visibility);
        CREATE TABLE claim_relations (
            id TEXT PRIMARY KEY, source_claim_id TEXT NOT NULL,
            target_claim_id TEXT NOT NULL, relation TEXT NOT NULL,
            created_at TEXT NOT NULL, payload TEXT NOT NULL, workspace_id TEXT NOT NULL
        );
        CREATE INDEX idx_claim_relations_source ON claim_relations(source_claim_id, created_at DESC);
        CREATE INDEX idx_claim_relations_target ON claim_relations(target_claim_id, created_at DESC);
        CREATE INDEX idx_claim_relations_workspace ON claim_relations(workspace_id, created_at DESC, id DESC);
    """)
    claims = []
    for i in range(claim_count):
        claim_id, knowledge_id = f"c{i:06d}", f"k{i:06d}"
        claims.append(claim_id)
        workspace = WORKSPACE if i % 10 else "workspace-b"
        visibility = "private" if i % 5 == 0 else "workspace"
        db.execute("INSERT INTO knowledge VALUES (?, ?, ?)", (knowledge_id, workspace, visibility))
        db.execute(
            "INSERT INTO claims VALUES (?, ?, ?, ?)",
            (claim_id, knowledge_id, workspace, json.dumps({"claim": claim_id})),
        )
        if visibility == "private" and i % 10 != 0:
            db.execute(
                "INSERT INTO resource_authorship VALUES ('knowledge', ?, ?, 'human', ?, 'personal_private')",
                (knowledge_id, workspace, PRINCIPAL),
            )
    for i in range(edge_count):
        source, target = (claims[n] for n in rng.sample(range(claim_count), 2))
        workspace = WORKSPACE if i % 8 else "workspace-b"
        relation_id = f"r{i:07d}"
        created = f"2026-12-{1 + i % 20:02d}T{i % 24:02d}:{i % 60:02d}:00"
        payload = json.dumps(
            {"id": relation_id, "source": source, "target": target, "relation": "supports"},
            sort_keys=True,
        )
        db.execute(
            "INSERT INTO claim_relations VALUES (?, ?, ?, 'supports', ?, ?, ?)",
            (relation_id, source, target, created, payload, workspace),
        )
    db.commit()
    return db, claims


VIS_SOURCE = """EXISTS (
    SELECT 1 FROM knowledge k
    WHERE k.id = source.knowledge_id AND k.workspace_id = source.workspace_id
      AND (k.visibility != 'private' OR EXISTS (
          SELECT 1 FROM resource_authorship a
          WHERE a.resource_type = 'knowledge' AND a.resource_id = k.id
            AND a.actor_kind = 'human' AND a.actor_id = ?
      ))
)"""
VIS_TARGET = VIS_SOURCE.replace("source.", "target.")


def per_claim(
    db: sqlite3.Connection, roots: list[str], workspace_id: str, principal_id: str, limit: int
) -> dict[str, list[str]]:
    result = {}
    for root in roots:
        rows = db.execute(
            f"""SELECT r.payload FROM claim_relations r
                JOIN claims source ON source.id = r.source_claim_id
                JOIN claims target ON target.id = r.target_claim_id
                WHERE (r.source_claim_id = ? OR r.target_claim_id = ?)
                  AND r.workspace_id = ? AND {VIS_SOURCE} AND {VIS_TARGET}
                ORDER BY r.created_at DESC, r.id DESC LIMIT ?""",
            (root, root, workspace_id, principal_id, principal_id, limit),
        ).fetchall()
        result[root] = [row[0] for row in rows]
    return result


def batched(
    db: sqlite3.Connection, roots: list[str], workspace_id: str, principal_id: str, limit: int
) -> dict[str, list[str]]:
    result = {root: [] for root in roots}
    # The chunk cap bounds the VALUES list; window partition preserves each root's LIMIT.
    for start in range(0, len(roots), 200):
        chunk = roots[start : start + 200]
        values = ",".join("(?)" for _ in chunk)
        sql = f"""WITH requested(claim_id) AS (VALUES {values}), ranked AS (
            SELECT q.claim_id, r.payload, r.created_at, r.id,
              ROW_NUMBER() OVER (
                PARTITION BY q.claim_id ORDER BY r.created_at DESC, r.id DESC
              ) AS rn
            FROM requested q
            JOIN claim_relations r
              ON (r.source_claim_id = q.claim_id OR r.target_claim_id = q.claim_id)
            JOIN claims source ON source.id = r.source_claim_id
            JOIN claims target ON target.id = r.target_claim_id
            WHERE r.workspace_id = ? AND {VIS_SOURCE} AND {VIS_TARGET}
        )
        SELECT claim_id, payload FROM ranked WHERE rn <= ?
        ORDER BY claim_id, created_at DESC, id DESC"""
        rows = db.execute(
            sql, (*chunk, workspace_id, principal_id, principal_id, limit)
        ).fetchall()
        for root, payload in rows:
            result[root].append(payload)
    return result


def measure(fn, repeats: int) -> tuple[float, float]:
    samples = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return statistics.median(samples), percentile(samples, 0.95)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--claims", type=int, default=2000)
    parser.add_argument("--edges", type=int, default=12000)
    parser.add_argument("--roots", type=int, nargs="+", default=[10, 50, 100, 400])
    parser.add_argument("--repeats", type=int, default=12)
    args = parser.parse_args()
    if (
        args.claims < 2 or args.edges < 1 or min(args.roots) < 1
        or max(args.roots) > args.claims or args.repeats < 2
    ):
        parser.error("claims >= 2, edges >= 1, roots in [1, claims], repeats >= 2 required")
    db, all_claims = fixture(args.claims, args.edges)
    rng = random.Random(23)
    print(
        "roots,per_claim_queries,batch_queries,per_claim_p50_ms,per_claim_p95_ms,"
        "batch_p50_ms,batch_p95_ms"
    )
    for count in args.roots:
        roots = rng.sample(all_claims, count)
        reference = per_claim(db, roots, WORKSPACE, PRINCIPAL, LIMIT)
        candidate = batched(db, roots, WORKSPACE, PRINCIPAL, LIMIT)
        assert candidate == reference, f"semantic mismatch at {count} roots"
        per_p50, per_p95 = measure(
            lambda: per_claim(db, roots, WORKSPACE, PRINCIPAL, LIMIT), args.repeats
        )
        batch_p50, batch_p95 = measure(
            lambda: batched(db, roots, WORKSPACE, PRINCIPAL, LIMIT), args.repeats
        )
        print(
            f"{count},{count},{math.ceil(count / 200)},"
            f"{per_p50:.4f},{per_p95:.4f},{batch_p50:.4f},{batch_p95:.4f}"
        )
    db.close()


if __name__ == "__main__":
    main()
