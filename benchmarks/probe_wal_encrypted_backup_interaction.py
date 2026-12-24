"""Probe SQLite WAL writes during online backup, then encrypt the snapshot.

This is a synthetic mechanism probe. It does not instantiate KnowledgeStore or
claim production capacity; it uses sqlite3.Connection.backup and the project's
production encrypted-envelope helper.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import resource
import sqlite3
import statistics
import tempfile
import threading
import time
from pathlib import Path

from humanity_os.backup_encryption import encrypt_backup_file

PAYLOAD = b"x" * 512
PASSPHRASE = "synthetic-benchmark-passphrase"


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA busy_timeout=10000")
    return db


def seed(path: Path, rows: int) -> None:
    with connect(path) as db:
        db.execute(
            "CREATE TABLE records ("
            "id INTEGER PRIMARY KEY, payload BLOB NOT NULL, digest TEXT NOT NULL)"
        )
        digest = hashlib.sha256(PAYLOAD).hexdigest()
        db.executemany(
            "INSERT INTO records(id, payload, digest) VALUES (?, ?, ?)",
            ((index, PAYLOAD, digest) for index in range(1, rows + 1)),
        )
        db.execute(
            "CREATE TABLE writer_commits ("
            "batch INTEGER PRIMARY KEY, last_id INTEGER NOT NULL)"
        )
        db.commit()


def validate_snapshot(
    path: Path, initial_rows: int, batch_size: int
) -> tuple[int, int]:
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"snapshot integrity_check failed: {integrity}")
        count, min_id, max_id, bad = db.execute(
            "SELECT COUNT(*), MIN(id), MAX(id), "
            "SUM(CASE WHEN digest != ? OR payload != ? THEN 1 ELSE 0 END) FROM records",
            (hashlib.sha256(PAYLOAD).hexdigest(), PAYLOAD),
        ).fetchone()
        commits, = db.execute("SELECT COUNT(*) FROM writer_commits").fetchone()
        if count and (min_id != 1 or max_id != count):
            raise RuntimeError("snapshot contains a gap or non-contiguous record IDs")
        if bad:
            raise RuntimeError("snapshot contains a payload/hash mismatch")
        commit_rows = db.execute(
            "SELECT batch, last_id FROM writer_commits ORDER BY batch"
        ).fetchall()
        if any(
            batch != index or last_id != initial_rows + batch * batch_size
            for index, (batch, last_id) in enumerate(commit_rows, 1)
        ):
            raise RuntimeError("snapshot contains an inconsistent writer commit marker")
        return count, commits


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int((len(ordered) * fraction) + 0.999999) - 1)]


def run_case(
    root: Path, name: str, initial_rows: int, writer_batches: int, batch_size: int
) -> dict[str, object]:
    database = root / f"{name}.sqlite3"
    snapshot = root / f"{name}.snapshot.sqlite3"
    encrypted = root / f"{name}.hosb"
    seed(database, initial_rows)
    stop = threading.Event()
    started = threading.Event()
    errors: list[str] = []
    latencies: list[float] = []

    def writer() -> None:
        next_id = initial_rows + 1
        batch = 0
        try:
            with connect(database) as db:
                started.set()
                while not stop.is_set() and batch < writer_batches:
                    values = [
                        (record_id, PAYLOAD, hashlib.sha256(PAYLOAD).hexdigest())
                        for record_id in range(next_id, next_id + batch_size)
                    ]
                    begin = time.perf_counter()
                    db.execute("BEGIN IMMEDIATE")
                    db.executemany(
                        "INSERT INTO records(id, payload, digest) VALUES (?, ?, ?)",
                        values,
                    )
                    batch += 1
                    db.execute(
                        "INSERT INTO writer_commits(batch, last_id) VALUES (?, ?)",
                        (batch, next_id + batch_size - 1),
                    )
                    db.commit()
                    latencies.append((time.perf_counter() - begin) * 1000)
                    next_id += batch_size
                    time.sleep(0.001)
        except Exception as exc:  # surfaced after join, never silently ignored
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:

    worker: threading.Thread | None = None
    if name == "concurrent":
        worker = threading.Thread(target=writer, name="wal-writer", daemon=True)
        worker.start()
        if not started.wait(timeout=10):
            raise RuntimeError("writer did not start")

    source = sqlite3.connect(database, timeout=10)
    target = sqlite3.connect(snapshot)
    backup_started = time.perf_counter()
    try:
        source.backup(target, pages=128, sleep=0.001)
    finally:
        target.close()
        source.close()
    backup_ms = (time.perf_counter() - backup_started) * 1000

    if worker is not None:
        stop.set()
        worker.join(timeout=30)
        if worker.is_alive():
            raise RuntimeError("writer did not stop within 30 seconds")
    if errors:
        raise RuntimeError("writer failed: " + "; ".join(errors))

    snapshot_rows, snapshot_commits = validate_snapshot(
        snapshot, initial_rows, batch_size
    )
    with sqlite3.connect(database) as source_db:
        source_rows, = source_db.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()
    encrypt_started = time.perf_counter()
    encrypt_backup_file(snapshot, encrypted, PASSPHRASE)
    encrypt_ms = (time.perf_counter() - encrypt_started) * 1000

    result = {
        "scenario": name,
        "initial_rows": initial_rows,
        "source_rows_after_writer": source_rows,
        "snapshot_rows": snapshot_rows,
        "snapshot_writer_commits": snapshot_commits,
        "writer_batches_committed": len(latencies),
        "backup_ms": round(backup_ms, 3),
        "encrypt_ms": round(encrypt_ms, 3),
        "snapshot_bytes": snapshot.stat().st_size,
        "encrypted_bytes": encrypted.stat().st_size,
        "writer_commit_p50_ms": (
            round(statistics.median(latencies), 3) if latencies else None
        ),
        "writer_commit_p95_ms": (
            round(percentile(latencies, 0.95), 3) if latencies else None
        ),
        "integrity": "PASS",
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--writer-batches", type=int, default=2_000)
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args()
    if args.rows < 1 or args.writer_batches < 1 or args.batch_size < 1:
        parser.error("rows, writer-batches and batch-size must be positive")

    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with tempfile.TemporaryDirectory(
        prefix="humanity-os-wal-encrypted-backup-"
    ) as directory:
        root = Path(directory)
        results = [
            run_case(root, "idle", args.rows, 0, args.batch_size),
            run_case(
                root, "concurrent", args.rows, args.writer_batches, args.batch_size
            ),
        ]
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps({
        "python": __import__("platform").python_version(),
        "sqlite": sqlite3.sqlite_version,
        "peak_rss_delta_platform_units": max(0, rss_after - rss_before),
        "results": results,
        "evidence_boundary": (
            "Synthetic file-backed SQLite workload using sqlite3 backup and the exact "
            "encrypted-envelope helper; not a production schema, multi-process "
            "topology, "
            "ASGI workload, restore test, or capacity/SLO estimate."
        ),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
