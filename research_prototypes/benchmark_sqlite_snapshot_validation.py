from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

from research_prototypes.sqlite_backup_generations import (
    open_published_snapshot,
    publish_generation,
)


def _build_database(path: Path, rows: int, payload_bytes: int) -> None:
    payload = os.urandom(payload_bytes)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE item (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO item(payload) VALUES (?)",
            ((payload,) for _ in range(rows)),
        )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _median_ms(operation, warmups: int, samples: int) -> float:
    for _ in range(warmups):
        operation()
    timings = []
    for _ in range(samples):
        started = time.perf_counter_ns()
        operation()
        timings.append((time.perf_counter_ns() - started) / 1_000_000)
    return round(statistics.median(timings), 3)


def run(rows: int, payload_bytes: int, warmups: int, samples: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="sqlite-backup-bench-") as temporary:
        root = Path(temporary)
        source = root / "source.sqlite"
        store = root / "store"
        _build_database(source, rows, payload_bytes)
        generation = publish_generation(source, store)

        def raw_open() -> None:
            uri = generation.resolve().as_uri() + "?mode=ro"
            with sqlite3.connect(uri, uri=True) as connection:
                connection.execute("SELECT count(*) FROM item").fetchone()

        def integrity_check() -> None:
            uri = generation.resolve().as_uri() + "?mode=ro"
            with sqlite3.connect(uri, uri=True) as connection:
                connection.execute("PRAGMA integrity_check").fetchone()

        def validated_open() -> None:
            with open_published_snapshot(store) as connection:
                connection.execute("SELECT count(*) FROM item").fetchone()

        return {
            "database_bytes": generation.stat().st_size,
            "rows": rows,
            "payload_bytes_per_row": payload_bytes,
            "warmups": warmups,
            "samples": samples,
            "median_ms": {
                "raw_read_only_open_and_count": _median_ms(raw_open, warmups, samples),
                "sha256_full_file": _median_ms(
                    lambda: _sha256(generation), warmups, samples
                ),
                "sqlite_integrity_check": _median_ms(
                    integrity_check, warmups, samples
                ),
                "validated_snapshot_open_and_count": _median_ms(
                    validated_open, warmups, samples
                ),
            },
            "sha256": _sha256(generation),
        }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Measure immutable SQLite snapshot-open validation overhead."
    )
    parser.add_argument("--rows", type=int, default=10_000)
    parser.add_argument("--payload-bytes", type=int, default=1_024)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--samples", type=int, default=7)
    args = parser.parse_args()
    if args.rows < 1 or args.payload_bytes < 1 or args.warmups < 0 or args.samples < 1:
        parser.error("rows/payload-bytes/samples must be positive; warmups cannot be negative")
    print(
        json.dumps(
            run(args.rows, args.payload_bytes, args.warmups, args.samples),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
