"""Probe bounded claim-neighborhood visibility query cost under degree skew.

Synthetic SQLite only. The split-query form is a research candidate, not a
production recommendation or a replacement for the store's authorization logic.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time

WORKSPACE = "workspace:probe"
PRINCIPAL = "principal:probe"
LIMIT = 100


def visibility(alias: str) -> str:
    return f"""EXISTS (
        SELECT 1 FROM knowledge k
        WHERE k.id = {alias}.knowledge_id
          AND k.workspace_id = {alias}.workspace_id
          AND (k.visibility != 'private' OR EXISTS (
              SELECT 1 FROM resource_authorship a
              WHERE a.resource_type = 'knowledge'
                AND a.resource_id = k.id
                AND a.workspace_id = k.workspace_id
                AND a.actor_kind = 'human'
                AND a.actor_id = ?
          ))
    )"""


def relation_authorship() -> str:
    return """EXISTS (
        SELECT 1 FROM resource_authorship ra
        WHERE ra.resource_type = 'claim_relations'
          AND ra.resource_id = r.id
          AND ra.workspace_id = r.workspace_id
    )"""


def build_database(degree: int) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE knowledge (
            id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, visibility TEXT NOT NULL
        );
        CREATE TABLE claims (
            id TEXT PRIMARY KEY, knowledge_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL
        );
        CREATE TABLE claim_relations (
            id TEXT PRIMARY KEY, source_claim_id TEXT NOT NULL,
            target_claim_id TEXT NOT NULL, created_at TEXT NOT NULL,
            workspace_id TEXT NOT NULL
        );
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL, actor_kind TEXT NOT NULL, actor_id TEXT
        );
        CREATE INDEX idx_claim_relations_source
            ON claim_relations(source_claim_id, created_at DESC);
        CREATE INDEX idx_claim_relations_target
            ON claim_relations(target_claim_id, created_at DESC);
        CREATE INDEX idx_authorship_resource
            ON resource_authorship(resource_type, resource_id, workspace_id);
    """)
    for index in range(degree + 1):
        claim_id, knowledge_id = f"claim:{index}", f"knowledge:{index}"
        private = index > 0 and index % 10 == 0
        db.execute(
            "INSERT INTO knowledge VALUES (?, ?, ?)",
            (knowledge_id, WORKSPACE, "private" if private else "workspace"),
        )
        db.execute(
            "INSERT INTO claims VALUES (?, ?, ?)",
            (claim_id, knowledge_id, WORKSPACE),
        )
        db.execute(
            "INSERT INTO resource_authorship VALUES (?, ?, ?, ?, ?)",
            ("knowledge", knowledge_id, WORKSPACE, "human",
             "principal:other" if private else PRINCIPAL),
        )
        if index:
            source, target = (
                ("claim:root", claim_id) if index % 2 else (claim_id, "claim:root")
            )
            relation_id = f"relation:{index}"
            db.execute(
                "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?)",
                (relation_id, source, target, f"{index // 2:012d}", WORKSPACE),
            )
            # Model orphan relation metadata: the production query must hide these.
            if index % 97:
                db.execute(
                    "INSERT INTO resource_authorship VALUES (?, ?, ?, ?, ?)",
                    ("claim_relations", relation_id, WORKSPACE, "human", PRINCIPAL),
                )
    db.execute(
        "INSERT INTO knowledge VALUES (?, ?, ?)",
        ("knowledge:root", WORKSPACE, "workspace"),
    )
    db.execute(
        "INSERT INTO claims VALUES (?, ?, ?)",
        ("claim:root", "knowledge:root", WORKSPACE),
    )
    db.execute(
        "INSERT INTO resource_authorship VALUES (?, ?, ?, ?, ?)",
        ("knowledge", "knowledge:root", WORKSPACE, "human", PRINCIPAL),
    )
    return db


def queries() -> tuple[str, str, tuple[object, ...], tuple[object, ...]]:
    source_visible, target_visible = visibility("source"), visibility("target")
    relation_visible = relation_authorship()
    current = f"""SELECT r.id FROM claim_relations r
        JOIN claims source ON source.id = r.source_claim_id
        JOIN claims target ON target.id = r.target_claim_id
        WHERE (r.source_claim_id = ? OR r.target_claim_id = ?)
          AND r.workspace_id = ?
          AND {relation_visible}
          AND {source_visible} AND {target_visible}
        ORDER BY r.created_at DESC, r.id DESC LIMIT {LIMIT}"""
    split = f"""WITH candidates AS (
        SELECT * FROM (
            SELECT r.id, r.source_claim_id, r.target_claim_id, r.created_at, r.workspace_id
            FROM claim_relations r
            JOIN claims source ON source.id = r.source_claim_id
            JOIN claims target ON target.id = r.target_claim_id
            WHERE r.workspace_id = ? AND r.source_claim_id = ?
              AND {relation_visible}
              AND {source_visible} AND {target_visible}
            ORDER BY r.created_at DESC, r.id DESC LIMIT {LIMIT}
        )
        UNION ALL
        SELECT * FROM (
            SELECT r.id, r.source_claim_id, r.target_claim_id, r.created_at, r.workspace_id
            FROM claim_relations r
            JOIN claims source ON source.id = r.source_claim_id
            JOIN claims target ON target.id = r.target_claim_id
            WHERE r.workspace_id = ? AND r.target_claim_id = ?
              AND {relation_visible}
              AND {source_visible} AND {target_visible}
            ORDER BY r.created_at DESC, r.id DESC LIMIT {LIMIT}
        )
    )
    SELECT id FROM candidates ORDER BY created_at DESC, id DESC LIMIT {LIMIT}"""
    return current, split, (
        "claim:root", "claim:root", WORKSPACE, PRINCIPAL, PRINCIPAL,
    ), (
        WORKSPACE, "claim:root", PRINCIPAL, PRINCIPAL,
        WORKSPACE, "claim:root", PRINCIPAL, PRINCIPAL,
    )


def measure(db: sqlite3.Connection, sql: str, params: tuple[object, ...], repeats: int):
    rows = db.execute(sql, params).fetchall()
    samples = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        db.execute(sql, params).fetchall()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    ordered = sorted(samples)
    return rows, {
        "p50_ms": round(statistics.median(samples), 4),
        "p95_ms": round(ordered[int(0.95 * (len(ordered) - 1))], 4),
    }


def run(degree: int, repeats: int) -> dict[str, object]:
    db = build_database(degree)
    current, split, current_params, split_params = queries()
    current_rows, current_stats = measure(db, current, current_params, repeats)
    split_rows, split_stats = measure(db, split, split_params, repeats)
    if current_rows != split_rows:
        raise AssertionError(
            f"result mismatch at degree={degree}: {len(current_rows)} != {len(split_rows)}"
        )
    plan = [row[3] for row in db.execute(
        "EXPLAIN QUERY PLAN " + current, current_params
    )]
    return {
        "degree": degree,
        "visible_rows": len(current_rows),
        "same_ordered_ids": True,
        "current": current_stats,
        "split_candidate": split_stats,
        "current_plan_markers": [
            item for item in plan
            if "MULTI-INDEX OR" in item or "SEARCH r" in item or "TEMP B-TREE" in item
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--degrees", nargs="+", type=int, default=[100, 1000, 10000])
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    print(json.dumps(
        [run(degree, args.repeats) for degree in args.degrees],
        indent=2,
    ))


if __name__ == "__main__":
    main()
