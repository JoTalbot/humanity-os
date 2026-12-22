"""Measure write and storage costs of an additive claim-cycle index.

The fixture mirrors ClaimGraphStore's relation constraints, current source/target
indexes, workspace indexes, append-only triggers, and authorship insert shape.
It is synthetic and is not an application end-to-end benchmark.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE knowledge (id TEXT PRIMARY KEY);
CREATE TABLE principals (id TEXT PRIMARY KEY);
CREATE TABLE claims (
    id TEXT PRIMARY KEY,
    knowledge_id TEXT NOT NULL REFERENCES knowledge(id),
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
);
CREATE TABLE claim_relations (
    id TEXT PRIMARY KEY,
    source_claim_id TEXT NOT NULL REFERENCES claims(id),
    target_claim_id TEXT NOT NULL REFERENCES claims(id),
    relation TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
    UNIQUE(source_claim_id, target_claim_id, relation),
    CHECK(source_claim_id <> target_claim_id)
);
CREATE TABLE resource_authorship (
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('human', 'service', 'system')),
    actor_id TEXT,
    visibility TEXT NOT NULL CHECK(visibility IN ('personal_private', 'workspace')),
    created_at TEXT NOT NULL,
    PRIMARY KEY(resource_type, resource_id),
    CHECK(
        (actor_kind IN ('human', 'service') AND actor_id IS NOT NULL)
        OR (actor_kind = 'system' AND actor_id IS NULL)
    )
);
CREATE INDEX idx_claim_relations_source
    ON claim_relations(source_claim_id, created_at DESC);
CREATE INDEX idx_claim_relations_target
    ON claim_relations(target_claim_id, created_at DESC);
CREATE INDEX idx_claim_relations_workspace_id ON claim_relations(workspace_id);
CREATE INDEX idx_claims_workspace_id ON claims(workspace_id);
CREATE INDEX idx_resource_authorship_scope
    ON resource_authorship(workspace_id, actor_kind, actor_id, visibility);
CREATE TRIGGER claim_relations_no_update
    BEFORE UPDATE ON claim_relations
    BEGIN SELECT RAISE(ABORT, 'claim_relations are append-only'); END;
CREATE TRIGGER claim_relations_no_delete
    BEFORE DELETE ON claim_relations
    BEGIN SELECT RAISE(ABORT, 'claim_relations are append-only'); END;
CREATE TRIGGER resource_authorship_actor_valid_insert
    BEFORE INSERT ON resource_authorship
    WHEN NEW.actor_kind = 'human'
      AND NOT EXISTS (SELECT 1 FROM principals WHERE id = NEW.actor_id)
    BEGIN SELECT RAISE(ABORT, 'resource author identity does not exist'); END;
"""

CANDIDATE_INDEX = """
CREATE INDEX idx_claim_relations_cycle_cover
ON claim_relations(source_claim_id, relation, workspace_id, target_claim_id)
"""
INSERT_RELATION = """
INSERT INTO claim_relations(
    id, source_claim_id, target_claim_id, relation, created_at, payload, workspace_id
) VALUES (?, ?, ?, ?, ?, ?, ?)
"""
INSERT_AUTHORSHIP = """
INSERT INTO resource_authorship(
    resource_type, resource_id, workspace_id, actor_kind, actor_id, visibility, created_at
) VALUES ('claim_relations', ?, ?, 'human', 'benchmark-actor', 'workspace', ?)
"""


def make_rows(count: int) -> list[tuple[str, ...]]:
    rows = []
    for index in range(count):
        source = index % 10_000
        target = (source + 1 + index % 97) % 10_000
        relation = ("depends_on", "supports", "contradicts", "duplicates")[index % 4]
        workspace = "workspace:a" if index % 10 else "workspace:b"
        relation_id = f"r{index:010d}"
        created = f"2026-12-{1 + index % 20:02d}T12:00:{index % 60:02d}+00:00"
        payload = f'{{"id":"{relation_id}"}}'
        rows.append((
            relation_id, f"c{source:08d}", f"c{target:08d}", relation,
            created, payload, workspace,
        ))
    return rows


def object_bytes(connection: sqlite3.Connection) -> dict[str, int]:
    try:
        return {
            name: pages * page_size
            for name, pages, page_size in connection.execute(
                "SELECT name, count(*), max(pgsize) FROM dbstat GROUP BY name"
            )
        }
    except sqlite3.OperationalError:
        return {}


def run_case(count: int, candidate: bool, repeats: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "benchmark.sqlite3"
        connection = sqlite3.connect(path, timeout=30)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.executescript(SCHEMA)
        connection.execute("INSERT INTO knowledge VALUES ('k1')")
        connection.execute("INSERT INTO principals VALUES ('benchmark-actor')")
        connection.executemany(
            """INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id)
               VALUES (?, 'k1', '2026-01-01', '{}', 'workspace:a')""",
            [(f"c{index:08d}",) for index in range(10_000)],
        )
        connection.commit()
        if candidate:
            connection.execute(CANDIDATE_INDEX)
            connection.commit()

        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        before_bytes = connection.execute("PRAGMA page_count").fetchone()[0] * page_size
        before_objects = object_bytes(connection)
        rows = make_rows(count)
        chunk_size = max(100, count // repeats)
        samples = []
        started_all = time.perf_counter()
        for offset in range(0, count, chunk_size):
            chunk = rows[offset:offset + chunk_size]
            started = time.perf_counter()
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany(INSERT_RELATION, chunk)
            connection.executemany(
                INSERT_AUTHORSHIP,
                [(row[0], row[6], row[4]) for row in chunk],
            )
            connection.commit()
            samples.append((time.perf_counter() - started) * 1000)

        elapsed = time.perf_counter() - started_all
        after_bytes = connection.execute("PRAGMA page_count").fetchone()[0] * page_size
        after_objects = object_bytes(connection)
        connection.close()

        ordered = sorted(samples)
        p95_index = min(len(ordered) - 1, int((len(ordered) - 1) * 0.95 + 0.999999))
        return {
            "rows": count,
            "index_configuration": "current_plus_candidate" if candidate else "current",
            "transactions": len(samples),
            "p50_transaction_ms": round(statistics.median(samples), 3),
            "p95_transaction_ms": round(ordered[p95_index], 3),
            "rows_per_second": round(count / elapsed, 1),
            "database_growth_bytes": after_bytes - before_bytes,
            "index_bytes": {
                name: size for name, size in after_objects.items()
                if name.startswith("idx_")
            },
            "index_growth_bytes": {
                name: size - before_objects.get(name, 0)
                for name, size in after_objects.items()
                if name.startswith("idx_")
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[10_000, 50_000])
    parser.add_argument("--runs", type=int, default=4)
    parser.add_argument("--transactions", type=int, default=20)
    args = parser.parse_args()
    if any(rows < 100 for rows in args.rows):
        parser.error("rows must be >= 100")
    if args.runs < 2 or args.transactions < 2:
        parser.error("runs and transactions must be >= 2")

    random.seed(20261222)
    results = []
    for count in args.rows:
        order = [False, True] * args.runs
        random.shuffle(order)
        for candidate in order:
            results.append(run_case(count, candidate, args.transactions))
    print(json.dumps({
        "benchmark": "claim-cycle-index-write-amplification",
        "python": os.sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
