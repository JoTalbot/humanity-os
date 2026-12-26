"""Probe Documents pagination cost under authorship visibility selectivity.

Synthetic SQLite research only. No production schema or runtime is modified.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time

WORKSPACE = "workspace-3"
PRINCIPAL = "principal:reader"
PAGE_SIZE = 30

INDEX_VARIANTS = {
    "primary_key": None,
    "covering_authorship": (
        "CREATE INDEX idx_authorship_cover_probe ON resource_authorship("
        "resource_type, resource_id, workspace_id, visibility, actor_kind, actor_id)"
    ),
}

QUERY = """SELECT d.id, d.created_at, d.filename
FROM documents d
WHERE d.workspace_id = ?
  AND (d.created_at, d.id) < (?, ?)
  AND EXISTS (
      SELECT 1 FROM resource_authorship a
      WHERE a.resource_type = 'documents'
        AND a.resource_id = d.id
        AND a.workspace_id = d.workspace_id
        AND (a.visibility != 'personal_private'
             OR (a.actor_kind = 'human' AND a.actor_id = ?))
  )
ORDER BY d.created_at DESC, d.id DESC
LIMIT ?"""


def build_database(rows: int, private_every: int, covering: bool) -> sqlite3.Connection:
    if type(rows) is not int or rows < 100:
        raise ValueError("rows must be an integer >= 100")
    if type(private_every) is not int or private_every < 0:
        raise ValueError("private_every must be a non-negative integer")
    connection = sqlite3.connect(":memory:")
    connection.execute("""CREATE TABLE documents (
        id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL,
        created_at TEXT NOT NULL, filename TEXT NOT NULL
    )""")
    connection.execute("""CREATE TABLE resource_authorship (
        resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
        workspace_id TEXT NOT NULL, visibility TEXT NOT NULL,
        actor_kind TEXT NOT NULL, actor_id TEXT,
        PRIMARY KEY(resource_type, resource_id)
    )""")
    docs, authorship = [], []
    for number in range(rows):
        resource_id = f"doc-{number:09d}"
        workspace = f"workspace-{number % 10}"
        private = private_every > 0 and (number // 10) % private_every == 0
        docs.append((resource_id, workspace, f"{number:012d}", "fixture.txt"))
        authorship.append((
            "documents", resource_id, workspace,
            "personal_private" if private else "workspace",
            "human", "principal:other" if private else PRINCIPAL,
        ))
    connection.executemany("INSERT INTO documents VALUES (?, ?, ?, ?)", docs)
    connection.executemany("INSERT INTO resource_authorship VALUES (?, ?, ?, ?, ?, ?)", authorship)
    connection.execute(
        "CREATE INDEX idx_documents_workspace_created_id "
        "ON documents(workspace_id, created_at DESC, id DESC)"
    )
    if covering:
        connection.execute(INDEX_VARIANTS["covering_authorship"])
    connection.execute("ANALYZE")
    return connection


def run_variant(rows: int, private_every: int, repeats: int, covering: bool) -> dict:
    if type(repeats) is not int or repeats < 1:
        raise ValueError("repeats must be a positive integer")
    connection = build_database(rows, private_every, covering)
    try:
        workspace_count = connection.execute(
            "SELECT COUNT(*) FROM documents WHERE workspace_id = ?", (WORKSPACE,)
        ).fetchone()[0]
        offset = max(0, (workspace_count * 9) // 10)
        cursor = connection.execute(
            "SELECT created_at, id FROM documents WHERE workspace_id = ? "
            "ORDER BY created_at DESC, id DESC LIMIT 1 OFFSET ?",
            (WORKSPACE, offset),
        ).fetchone()
        if cursor is None:
            raise ValueError("fixture produced no cursor")
        params = (WORKSPACE, cursor[0], cursor[1], PRINCIPAL, PAGE_SIZE)
        plan = [row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + QUERY, params)]
        samples, result = [], None
        for _ in range(repeats):
            started = time.perf_counter_ns()
            current = connection.execute(QUERY, params).fetchall()
            samples.append((time.perf_counter_ns() - started) / 1_000_000)
            ids = [row[0] for row in current]
            if result is not None and ids != result:
                raise AssertionError("result order changed between repetitions")
            result = ids
        return {
            "variant": "covering_authorship" if covering else "primary_key",
            "rows": rows,
            "private_every": private_every,
            "visible_rows_returned": len(result or []),
            "result_ids": result or [],
            "p50_ms": statistics.median(samples),
            "p95_ms": sorted(samples)[min(len(samples) - 1, int(len(samples) * 0.95))],
            "query_plan": plan,
        }
    finally:
        connection.close()


def run_probe(rows: int = 100_000, private_every: int = 5, repeats: int = 15) -> dict:
    baseline = run_variant(rows, private_every, repeats, False)
    covering = run_variant(rows, private_every, repeats, True)
    if baseline["result_ids"] != covering["result_ids"]:
        raise AssertionError("authorship index variants returned different ordered IDs")
    for result in (baseline, covering):
        result.pop("result_ids")
    return {
        "fixture": {"rows": rows, "private_every": private_every, "repeats": repeats},
        "results": [baseline, covering],
        "interpretation": (
            "Synthetic in-memory SQLite timing only; not production latency, "
            "write amplification, disk size, concurrency, or capacity evidence."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--private-every", type=int, default=5,
                        help="0 means no personal-private rows")
    parser.add_argument("--repeats", type=int, default=15)
    args = parser.parse_args()
    print(json.dumps(run_probe(args.rows, args.private_every, args.repeats), indent=2))


if __name__ == "__main__":
    main()
