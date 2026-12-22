"""File-backed SQLite WAL probe for visibility-aware relation batching.

Synthetic research only: compares per-root and bounded batched reads while a
separate connection performs small WAL writes. It does not model application
latency or authorize a production query change.
"""
from __future__ import annotations

import argparse
import math
import random
import sqlite3
import statistics
import tempfile
import threading
import time
from pathlib import Path

MAX_BATCH_ROOTS = 200
MAX_LIMIT = 100
VISIBILITY = """
EXISTS (
 SELECT 1 FROM knowledge k
 WHERE k.id = endpoint.knowledge_id
   AND k.workspace_id = endpoint.workspace_id
   AND (k.visibility != 'private' OR EXISTS (
     SELECT 1 FROM resource_authorship a
     WHERE a.resource_type='knowledge' AND a.resource_id=k.id
       AND a.actor_kind='human' AND a.actor_id=?
   ))
)
"""


def validate(roots: list[str], limit: int, batched: bool) -> None:
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("limit must be in 1..100")
    if len(set(roots)) != len(roots):
        raise ValueError("root IDs must be unique")
    if batched and len(roots) > MAX_BATCH_ROOTS:
        raise ValueError("batch root count exceeds 200")


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.execute("PRAGMA busy_timeout=5000")
    return db


def build(path: Path, claims: int, relations: int) -> None:
    rng = random.Random(20261222)
    db = connect(path)
    try:
        mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if mode.lower() != "wal":
            raise RuntimeError(f"WAL mode unavailable: {mode}")
        db.executescript("""
          CREATE TABLE knowledge(id TEXT PRIMARY KEY, workspace_id TEXT, visibility TEXT);
          CREATE TABLE resource_authorship(resource_type TEXT, resource_id TEXT,
            workspace_id TEXT, actor_kind TEXT, actor_id TEXT);
          CREATE TABLE claims(id TEXT PRIMARY KEY, knowledge_id TEXT, workspace_id TEXT);
          CREATE TABLE claim_relations(id TEXT PRIMARY KEY, source_claim_id TEXT,
            target_claim_id TEXT, relation TEXT, created_at TEXT, payload TEXT,
            workspace_id TEXT);
          CREATE INDEX rel_source_order ON claim_relations(source_claim_id, created_at DESC, id DESC);
          CREATE INDEX rel_target_order ON claim_relations(target_claim_id, created_at DESC, id DESC);
        """)
        by_ws = {"w0": [], "w1": []}
        for i in range(claims):
            ws, kid, cid = ("w0" if i % 2 == 0 else "w1"), f"k{i}", f"c{i}"
            visibility = "private" if i % 4 < 2 else "shared"
            author = "alice" if i % 8 < 4 else "bob"
            db.execute("INSERT INTO knowledge VALUES(?,?,?)", (kid, ws, visibility))
            db.execute("INSERT INTO resource_authorship VALUES('knowledge',?,?, 'human',?)",
                       (kid, ws, author))
            db.execute("INSERT INTO claims VALUES(?,?,?)", (cid, kid, ws))
            by_ws[ws].append(cid)
        for i in range(relations):
            ws = "w0" if i % 2 == 0 else "w1"
            src, dst = rng.sample(by_ws[ws], 2)
            db.execute("INSERT INTO claim_relations VALUES(?,?,?,?,?,?,?)",
                       (f"r{i}", src, dst, "supports", f"{i:012d}", f"p{i}", ws))
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        db.close()


def per_root(db: sqlite3.Connection, roots: list[str], principal: str, limit: int) -> dict[str, list[str]]:
    validate(roots, limit, False)
    result = {}
    sql = f"""
      SELECT r.payload FROM claim_relations r
      JOIN claims source ON source.id=r.source_claim_id
      JOIN claims target ON target.id=r.target_claim_id
      WHERE (r.source_claim_id=? OR r.target_claim_id=?)
        AND r.workspace_id='w0'
        AND {VISIBILITY.replace('endpoint.', 'source.')}
        AND {VISIBILITY.replace('endpoint.', 'target.')}
      ORDER BY r.created_at DESC, r.id DESC LIMIT ?
    """
    for root in roots:
        rows = db.execute(sql, (root, root, principal, principal, limit)).fetchall()
        result[root] = [row[0] for row in rows]
    return result


def batched(db: sqlite3.Connection, roots: list[str], principal: str, limit: int) -> dict[str, list[str]]:
    validate(roots, limit, True)
    if not roots:
        return {}
    values = ",".join("(?,?)" for _ in roots)
    params = [item for ordinal, root in enumerate(roots) for item in (root, ordinal)]
    params.extend((principal, principal, limit))
    sql = f"""
      WITH roots(root_id, ordinal) AS (VALUES {values}),
      ranked AS (
        SELECT roots.root_id, roots.ordinal, r.payload,
          ROW_NUMBER() OVER(PARTITION BY roots.root_id ORDER BY r.created_at DESC,r.id DESC) rn
        FROM roots JOIN claim_relations r
          ON (r.source_claim_id=roots.root_id OR r.target_claim_id=roots.root_id)
        JOIN claims source ON source.id=r.source_claim_id
        JOIN claims target ON target.id=r.target_claim_id
        WHERE r.workspace_id='w0'
          AND {VISIBILITY.replace('endpoint.', 'source.')}
          AND {VISIBILITY.replace('endpoint.', 'target.')}
      )
      SELECT root_id,payload FROM ranked WHERE rn<=? ORDER BY ordinal,rn
    """
    result = {root: [] for root in roots}
    for root, payload in db.execute(sql, params):
        result[root].append(payload)
    return result


def verify(path: Path, roots: list[str]) -> None:
    db = connect(path)
    try:
        for who in ("alice", "bob"):
            for limit in (1, 7, 100):
                db.execute("BEGIN")
                left = per_root(db, roots, who, limit)
                right = batched(db, roots, who, limit)
                db.execute("ROLLBACK")
                assert left == right, (who, limit)
        assert per_root(db, [], "alice", 1) == batched(db, [], "alice", 1) == {}
    finally:
        db.close()


def run(path: Path, roots: list[str], principal: str, limit: int, repeats: int) -> tuple[float, float]:
    db = connect(path)
    a, b = [], []
    try:
        for _ in range(repeats):
            # One explicit transaction gives the multi-query reference a
            # stable snapshot, matching the batch SELECT's snapshot semantics.
            db.execute("BEGIN")
            start = time.perf_counter()
            expected = per_root(db, roots, principal, limit)
            a.append((time.perf_counter() - start) * 1000)
            db.execute("ROLLBACK")
            db.execute("BEGIN")
            start = time.perf_counter()
            actual = batched(db, roots, principal, limit)
            b.append((time.perf_counter() - start) * 1000)
            db.execute("ROLLBACK")
            assert expected == actual
    finally:
        db.close()
    return statistics.median(a), statistics.median(b)


def writer(
    path: Path,
    claims: list[str],
    stop: threading.Event,
    started: threading.Event,
    total_inserts: list[int],
    commit_latencies: list[float],
    errors: list[str],
) -> None:
    db = connect(path)
    n = 0
    try:
        started.set()
        while not stop.is_set():
            source = claims[n % len(claims)]
            target = claims[(n + 1) % len(claims)]
            try:
                db.execute("BEGIN IMMEDIATE")
                relation_id = f"writer-{n}"
                created_at = f"w{n:011d}"
                db.execute(
                    """INSERT INTO claim_relations
                       (id, source_claim_id, target_claim_id, relation,
                        created_at, payload, workspace_id)
                       VALUES (?, ?, ?, 'supports', ?, ?, 'w0')""",
                    (relation_id, source, target, created_at, relation_id),
                )
                db.execute(
                    """INSERT INTO resource_authorship
                       (resource_type, resource_id, workspace_id, actor_kind, actor_id)
                       VALUES ('claim_relations', ?, 'w0', 'human', 'alice')""",
                    (relation_id,),
                )
                commit_started = time.perf_counter()
                db.execute("COMMIT")
                commit_latencies.append((time.perf_counter() - commit_started) * 1000)
                n += 1
            except Exception as exc:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                errors.append(f"{type(exc).__name__}: {exc}")
                break
            time.sleep(0.001)
    finally:
        total_inserts[0] = n
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claims", type=int, default=1000)
    parser.add_argument("--relations", type=int, default=4000)
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if args.claims < 4 or args.relations < 0 or args.repeats < 1:
        parser.error("claims >= 4, relations >= 0, repeats >= 1 required")
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-probe-") as tmp:
        path = Path(tmp) / "probe.sqlite3"
        build(path, args.claims, args.relations)
        roots = [f"c{i}" for i in range(0, min(args.claims, 400), 2)]
        verify(path, roots)
        writer_claims = [f"c{i}" for i in range(0, args.claims, 2)]
        pinned = connect(path)
        pinned.execute("BEGIN")
        pinned_before = pinned.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE workspace_id='w0'"
        ).fetchone()[0]
        stop, started = threading.Event(), threading.Event()
        total_inserts, commit_latencies, errors = [0], [], []
        thread = threading.Thread(
            target=writer,
            args=(path, writer_claims, stop, started, total_inserts, commit_latencies, errors),
            daemon=True,
        )
        thread.start()
        if not started.wait(timeout=5):
            stop.set()
            thread.join(timeout=5)
            pinned.execute("ROLLBACK")
            pinned.close()
            raise RuntimeError("relation writer did not start")
        try:
            for count in (10, 50, 100, 200):
                selected = roots[:count]
                if len(selected) != count:
                    continue
                for principal in ("alice", "bob"):
                    per_ms, batch_ms = run(path, selected, principal, 100, args.repeats)
                    print(f"roots={count} principal={principal} per_root_p50_ms={per_ms:.3f} "
                          f"batch_p50_ms={batch_ms:.3f} queries={count}/1")
        finally:
            stop.set()
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("relation writer did not stop within 10 seconds")
        if errors:
            raise RuntimeError(f"relation writer failed: {errors[0]}")
        passive_db = connect(path)
        try:
            passive = passive_db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
            pinned_after = pinned.execute(
                "SELECT COUNT(*) FROM claim_relations WHERE workspace_id='w0'"
            ).fetchone()[0]
        finally:
            passive_db.close()
        pinned.execute("ROLLBACK")
        pinned.close()
        checkpoint_db = connect(path)
        try:
            truncate = checkpoint_db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            mode = checkpoint_db.execute("PRAGMA journal_mode").fetchone()[0]
            final_relations = checkpoint_db.execute(
                "SELECT COUNT(*) FROM claim_relations WHERE workspace_id='w0'"
            ).fetchone()[0]
            if not commit_latencies:
                raise RuntimeError("relation writer completed without a successful COMMIT")
            ordered = sorted(commit_latencies)
            p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]
            print(
                f"journal_mode={mode} total_committed_relation_inserts={total_inserts[0]} "
                f"writer_commit_p50_ms={statistics.median(commit_latencies):.3f} "
                f"writer_commit_p95_ms={p95:.3f} "
                f"pinned_rows_before={pinned_before} pinned_rows_after={pinned_after} "
                f"passive_checkpoint={tuple(passive)} truncate_checkpoint={tuple(truncate)} "
                f"final_w0_relations={final_relations} writer_errors={len(errors)} "
                f"snapshot_equivalence=PASS"
            )
        finally:
            checkpoint_db.close()


if __name__ == "__main__":
    main()
