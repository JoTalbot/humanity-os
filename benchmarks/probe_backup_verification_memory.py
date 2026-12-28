"""Synthetic memory-scaling probe for SQLite backup payload verification.

Run with: python benchmarks/probe_backup_verification_memory.py
Linux-only: reports process high-water RSS via resource.getrusage().
"""
from __future__ import annotations

import argparse
import json
import resource
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

TABLES = (
    "knowledge",
    "knowledge_conflicts",
    "decisions",
    "knowledge_revisions",
    "evidence_assessments",
    "claims",
    "claim_relations",
    "reasoning_runs",
    "claim_assessments",
)
ROW_BYTES = 4096


def _worker(database: Path, mode: str) -> dict[str, int | str]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    baseline_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    count = 0
    if mode == "fetchall":
        # Mirrors verify_backup's ownership pattern: fetch each payload table
        # completely, keep every result list alive, then validate afterward.
        retained = [
            connection.execute(f"SELECT payload FROM {table}").fetchall()
            for table in TABLES
        ]
        count = sum(len(rows) for rows in retained)
        for rows in retained:
            for row in rows:
                json.loads(row[0])
    else:
        # Candidate shape only: process one cursor at a time and release each
        # decoded payload before advancing to the next row.
        for table in TABLES:
            cursor = connection.execute(f"SELECT payload FROM {table}")
            for row in cursor:
                json.loads(row[0])
                count += 1
    peak_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    connection.close()
    return {
        "mode": mode,
        "rows_validated": count,
        "baseline_rss_kib": baseline_kib,
        "peak_rss_kib": peak_kib,
        "peak_delta_kib": max(0, peak_kib - baseline_kib),
    }


def _create_database(path: Path, size_mib: int) -> int:
    connection = sqlite3.connect(path)
    for table in TABLES:
        connection.execute(
            f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
        )
    # Keep each JSON payload close to 4 KiB. Repeated content intentionally
    # isolates Python row materialization from compression/content entropy.
    payload = json.dumps({"body": "x" * (ROW_BYTES - 32)}, separators=(",", ":"))
    payload_bytes = len(payload.encode("utf-8"))
    rows_per_table = max(1, size_mib * 1024 * 1024 // (len(TABLES) * payload_bytes))
    batch = [(payload,) for _ in range(rows_per_table)]
    for table in TABLES:
        connection.executemany(f"INSERT INTO {table}(payload) VALUES (?)", batch)
    connection.commit()
    connection.close()
    return rows_per_table * len(TABLES)


def run_probe(sizes_mib: list[int]) -> list[dict[str, object]]:
    results = []
    with tempfile.TemporaryDirectory(prefix="humanity-os-backup-verify-") as directory:
        root = Path(directory)
        worker = Path(__file__).resolve()
        for size_mib in sizes_mib:
            database = root / f"backup-{size_mib}mib.sqlite3"
            row_count = _create_database(database, size_mib)
            measurements = {}
            for mode in ("fetchall", "stream"):
                completed = subprocess.run(
                    [sys.executable, str(worker), "--worker", str(database), mode],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                measurements[mode] = json.loads(completed.stdout)
            if measurements["fetchall"]["rows_validated"] != row_count:
                raise RuntimeError("fetchall row count mismatch")
            if measurements["stream"]["rows_validated"] != row_count:
                raise RuntimeError("stream row count mismatch")
            results.append(
                {
                    "requested_payload_mib": size_mib,
                    "rows": row_count,
                    "fetchall": measurements["fetchall"],
                    "stream": measurements["stream"],
                }
            )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes-mib", nargs="+", type=int, default=[12, 48, 96])
    parser.add_argument("--worker", type=Path)
    parser.add_argument("mode", nargs="?", choices=("fetchall", "stream"))
    args = parser.parse_args()
    if args.worker is not None:
        if args.mode is None:
            parser.error("worker mode is required")
        print(json.dumps(_worker(args.worker, args.mode), sort_keys=True))
        return
    if any(size <= 0 for size in args.sizes_mib):
        parser.error("all sizes must be positive")
    print(json.dumps(run_probe(args.sizes_mib), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
