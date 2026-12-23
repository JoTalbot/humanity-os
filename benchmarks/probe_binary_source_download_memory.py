#!/usr/bin/env python3
"""Measure per-worker RSS growth while decoding stored binary-source rows."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import multiprocessing as mp
import os
import sqlite3
import statistics
import tempfile
from pathlib import Path


def _rss_bytes() -> int:
    """Read this process' resident set size from Linux procfs."""
    with Path("/proc/self/status").open(encoding="ascii") as status:
        for line in status:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    raise RuntimeError("VmRSS is unavailable")


def _download_worker(database_path: str, barrier, result_queue) -> None:
    before = _rss_bytes()
    connection = sqlite3.connect(database_path)
    encoded, expected_digest, expected_bytes = connection.execute(
        "SELECT payload_base64, source_sha256, source_bytes FROM source_payload"
    ).fetchone()
    content = base64.b64decode(encoded, validate=True)
    actual_digest = hashlib.sha256(content).hexdigest()
    after = _rss_bytes()
    result_queue.put({
        "ok": len(content) == expected_bytes and actual_digest == expected_digest,
        "bytes": len(content),
        "rss_before": before,
        "rss_after": after,
        "rss_delta": after - before,
    })
    # Keep both the base64 row value and decoded bytes alive until every worker
    # has reached the same sampling point.
    barrier.wait(timeout=60)
    barrier.wait(timeout=60)
    connection.close()


def _one_run(database_path: str, workers: int) -> list[dict[str, int | bool]]:
    context = mp.get_context("spawn")
    barrier = context.Barrier(workers + 1)
    result_queue = context.Queue()
    processes = [
        context.Process(
            target=_download_worker,
            args=(database_path, barrier, result_queue),
        )
        for _ in range(workers)
    ]
    for process in processes:
        process.start()
    try:
        barrier.wait(timeout=60)
        results = [result_queue.get(timeout=60) for _ in processes]
        barrier.wait(timeout=60)
    finally:
        for process in processes:
            process.join(timeout=60)
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
    if any(process.exitcode != 0 for process in processes):
        raise RuntimeError(f"Worker exit codes: {[p.exitcode for p in processes]}")
    if not all(result["ok"] for result in results):
        raise RuntimeError("A decoded source failed its SHA-256 integrity check")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, default=10)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if os.name != "posix" or not Path("/proc/self/status").exists():
        parser.error("This probe requires Linux procfs")
    if not 1 <= args.size_mib <= 10 or args.repeats < 1:
        parser.error("--size-mib must be 1..10 and --repeats must be >= 1")
    if any(workers < 1 or workers > 16 for workers in args.workers):
        parser.error("worker counts must be between 1 and 16")

    size = args.size_mib * 1024 * 1024
    payload = bytes(index % 251 for index in range(size))
    encoded = base64.b64encode(payload).decode("ascii")
    digest = hashlib.sha256(payload).hexdigest()
    with tempfile.TemporaryDirectory(prefix="humanity-source-read-") as directory:
        database_path = str(Path(directory) / "source.sqlite3")
        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "CREATE TABLE source_payload "
                "(payload_base64 TEXT NOT NULL, source_sha256 TEXT NOT NULL, source_bytes INTEGER NOT NULL)"
            )
            connection.execute(
                "INSERT INTO source_payload VALUES (?, ?, ?)", (encoded, digest, size)
            )
        del payload, encoded

        for workers in args.workers:
            runs = [_one_run(database_path, workers) for _ in range(args.repeats)]
            per_worker = [
                result["rss_delta"] / (1024 * 1024)
                for run in runs for result in run
            ]
            summed = [
                sum(result["rss_delta"] for result in run) / (1024 * 1024)
                for run in runs
            ]
            print(json.dumps({
                "workers": workers,
                "source_mib": args.size_mib,
                "repeats": args.repeats,
                "verified_payloads": sum(len(run) for run in runs),
                "per_worker_rss_delta_mib_median": round(
                    statistics.median(per_worker), 2
                ),
                "sum_worker_rss_delta_mib_median": round(
                    statistics.median(summed), 2
                ),
                "sum_worker_rss_delta_mib_range": [
                    round(min(summed), 2), round(max(summed), 2)
                ],
            }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
