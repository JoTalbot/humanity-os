#!/usr/bin/env python3
"""Compare per-root and bounded batched claim-relation reads with visibility filters.

This is a synthetic SQLite probe, not an application benchmark. Both query shapes
retain workspace and both-endpoint private-knowledge visibility predicates.
"""
from __future__ import annotations

import argparse
import random
import sqlite3
import statistics
import time


VISIBILITY_SOURCE = """
EXISTS (
    SELECT 1 FROM knowledge k
    WHERE k.id = source.knowledge_id
      AND k.workspace_id = source.workspace_id
      AND (k.visibility != 'private' OR EXISTS (
          SELECT 1 FROM resource_authorship a
          WHERE a.resource_type = 'knowledge'
            AND a.resource_id = k.id
            AND a.actor_kind = 'human'
            AND a.actor_id = ?
      ))
)
"""
VISIBILITY_TARGET = VISIBILITY_SOURCE.replace("source.", "target.")
MAX_BATCH_ROOTS = 200
MIN_RELATION_LIMIT = 1
MAX_RELATION_LIMIT = 100


def build_database(claim_count: int, relation_count: int, seed: int) -> sqlite3.Connection:
    rng = random.Random(seed)
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE knowledge (
            id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, visibility TEXT NOT NULL
        );
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL, actor_kind TEXT NOT NULL, actor_id TEXT NOT NULL
        );
        CREATE TABLE claims (
            id TEXT PRIMARY KEY, knowledge_id TEXT NOT NULL, workspace_id TEXT NOT NULL
        );
        CREATE TABLE claim_relations (
            id TEXT PRIMARY KEY, source_claim_id TEXT NOT NULL, target_claim_id TEXT NOT NULL,
            relation TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL,
            workspace_id TEXT NOT NULL
        );
        CREATE INDEX idx_probe_rel_source ON claim_relations(source_claim_id, created_at DESC, id DESC);
        CREATE INDEX idx_probe_rel_target ON claim_relations(target_claim_id, created_at DESC, id DESC);
        CREATE INDEX idx_probe_rel_workspace ON claim_relations(workspace_id, created_at DESC, id DESC);
    """)
    claims_by_workspace = {"w0": [], "w1": []}
    for index in range(claim_count):
        workspace = "w0" if index % 2 == 0 else "w1"
        knowledge_id = f"k{index}"
        claim_id = f"c{index}"
        visibility = "private" if index % 4 in (0, 1) else "shared"
        author = "alice" if index % 8 < 4 else "bob"
        db.execute("INSERT INTO knowledge VALUES (?, ?, ?)", (knowledge_id, workspace, visibility))
        db.execute(
            "INSERT INTO resource_authorship VALUES ('knowledge', ?, ?, 'human', ?)",
            (knowledge_id, workspace, author),
        )
        db.execute("INSERT INTO claims VALUES (?, ?, ?)", (claim_id, knowledge_id, workspace))
        claims_by_workspace[workspace].append(claim_id)
    for index in range(relation_count):
        workspace = "w0" if index % 2 == 0 else "w1"
        source, target = rng.sample(claims_by_workspace[workspace], 2)
        relation_id = f"r{index}"
        created_at = f"2026-12-{(index % 28) + 1:02d}T00:00:{index % 60:02d}"
        db.execute(
            "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?, ?, ?)",
            (relation_id, source, target, "supports", created_at, relation_id, workspace),
        )
    db.commit()
    return db


def validate_request(roots: list[str], per_root_limit: int, *, batched_read: bool) -> None:
    if not MIN_RELATION_LIMIT <= per_root_limit <= MAX_RELATION_LIMIT:
        raise ValueError(
            f"per-root limit must be between {MIN_RELATION_LIMIT} and {MAX_RELATION_LIMIT}"
        )
    if len(set(roots)) != len(roots):
        raise ValueError("Root claim IDs must be unique")
    if batched_read and len(roots) > MAX_BATCH_ROOTS:
        raise ValueError(f"Batch root count must not exceed {MAX_BATCH_ROOTS}")


def per_root(db: sqlite3.Connection, roots: list[str], workspace: str,
             principal: str, per_root_limit: int) -> dict[str, list[str]]:
    validate_request(roots, per_root_limit, batched_read=False)
    output: dict[str, list[str]] = {}
    sql = f"""
        SELECT r.payload
        FROM claim_relations r
        JOIN claims source ON source.id = r.source_claim_id
        JOIN claims target ON target.id = r.target_claim_id
        WHERE (r.source_claim_id = ? OR r.target_claim_id = ?)
          AND r.workspace_id = ?
          AND {VISIBILITY_SOURCE}
          AND {VISIBILITY_TARGET}
        ORDER BY r.created_at DESC, r.id DESC
        LIMIT ?
    """
    for root in roots:
        rows = db.execute(
            sql, (root, root, workspace, principal, principal, per_root_limit)
        ).fetchall()
        output[root] = [row[0] for row in rows]
    return output


def batched(db: sqlite3.Connection, roots: list[str], workspace: str,
            principal: str, per_root_limit: int) -> dict[str, list[str]]:
    validate_request(roots, per_root_limit, batched_read=True)
    if not roots:
        return {}
    values = ", ".join("(?, ?)" for _ in roots)
    params: list[object] = []
    for ordinal, root in enumerate(roots):
        params.extend((root, ordinal))
    sql = f"""
        WITH roots(root_id, ordinal) AS (VALUES {values}),
        ranked AS (
            SELECT roots.root_id, roots.ordinal, r.payload,
                   ROW_NUMBER() OVER (
                       PARTITION BY roots.root_id
                       ORDER BY r.created_at DESC, r.id DESC
                   ) AS row_number
            FROM roots
            JOIN claim_relations r
              ON (r.source_claim_id = roots.root_id OR r.target_claim_id = roots.root_id)
            JOIN claims source ON source.id = r.source_claim_id
            JOIN claims target ON target.id = r.target_claim_id
            WHERE r.workspace_id = ?
              AND {VISIBILITY_SOURCE}
              AND {VISIBILITY_TARGET}
        )
        SELECT root_id, payload FROM ranked
        WHERE row_number <= ?
        ORDER BY ordinal, row_number
    """
    params.extend((workspace, principal, principal, per_root_limit))
    output = {root: [] for root in roots}
    for root, payload in db.execute(sql, params):
        output[root].append(payload)
    return output


def run_case(db: sqlite3.Connection, roots: list[str], workspace: str,
             principal: str, limit: int, repeats: int) -> tuple[float, float]:
    expected = per_root(db, roots, workspace, principal, limit)
    actual = batched(db, roots, workspace, principal, limit)
    assert actual == expected, "batched result differs from per-root reference"
    per_times: list[float] = []
    batch_times: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        per_root(db, roots, workspace, principal, limit)
        per_times.append((time.perf_counter() - start) * 1000)
        start = time.perf_counter()
        batched(db, roots, workspace, principal, limit)
        batch_times.append((time.perf_counter() - start) * 1000)
    return statistics.median(per_times), statistics.median(batch_times)


def verify_edge_cases(db: sqlite3.Connection) -> None:
    """Check empty/missing roots and production-compatible limit boundaries."""
    roots = ["c0", "c2", "missing-root"]
    assert per_root(db, [], "w0", "alice", 1) == batched(db, [], "w0", "alice", 1) == {}
    for principal in ("alice", "bob"):
        for limit in (1, 3, MAX_RELATION_LIMIT):
            assert per_root(db, roots, "w0", principal, limit) == batched(
                db, roots, "w0", principal, limit
            )
    empty_db = build_database(4, 0, seed=7)
    try:
        roots_without_relations = ["c0", "c2"]
        for principal in ("alice", "bob"):
            assert per_root(empty_db, roots_without_relations, "w0", principal, 5) == batched(
                empty_db, roots_without_relations, "w0", principal, 5
            )
    finally:
        empty_db.close()
    for reader in (per_root, batched):
        try:
            reader(db, ["c0", "c0"], "w0", "alice", 5)
        except ValueError:
            pass
        else:
            raise AssertionError("duplicate roots must be rejected by both readers")
        for invalid_limit in (0, -1, MAX_RELATION_LIMIT + 1):
            try:
                reader(db, ["c0"], "w0", "alice", invalid_limit)
            except ValueError:
                pass
            else:
                raise AssertionError("both readers must enforce the production limit range")
    try:
        batched(db, [f"c{i}" for i in range(MAX_BATCH_ROOTS + 1)], "w0", "alice", 5)
    except ValueError:
        pass
    else:
        raise AssertionError("oversized batches must be rejected")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claims", type=int, default=2000)
    parser.add_argument("--relations", type=int, default=10000)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.claims < 4 or args.relations < 0 or args.repeats < 1:
        parser.error("--claims must be >= 4, --relations >= 0, and --repeats >= 1")
    db = build_database(args.claims, args.relations, seed=20261222)
    try:
        verify_edge_cases(db)
        roots = [f"c{index}" for index in range(0, args.claims, 2)]
        for principal in ("alice", "bob"):
            for count in (10, 50, 100, 200):
                selected = roots[:count]
                if len(selected) != count:
                    continue
                per_ms, batch_ms = run_case(db, selected, "w0", principal, 100, args.repeats)
                print(
                    f"principal={principal} roots={count} "
                    f"per_root_p50_ms={per_ms:.3f} batch_p50_ms={batch_ms:.3f} "
                    f"query_count={count}/1"
                )
    finally:
        db.close()


if __name__ == "__main__":
    main()
