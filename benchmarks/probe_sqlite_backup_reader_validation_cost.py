"""Measure the validation work performed before opening an immutable backup reader.

This is a local research probe, not a production latency benchmark. It compares
raw SQLite open with the prototype's full digest + integrity-check path and
reports database size so results can be interpreted across cache states.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import time
from pathlib import Path

from research_prototypes.sqlite_backup_generations import (
    open_published_snapshot,
    publish_generation,
)


def _build_database(path: Path, mebibytes: int) -> int:
    payload = b"x" * (1024 * 1024)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE payload (id INTEGER PRIMARY KEY, body BLOB NOT NULL)")
        remaining = mebibytes
        row_id = 0
        while remaining:
            chunk = payload[: min(remaining, 1) * 1024 * 1024]
            connection.execute("INSERT INTO payload(body) VALUES (?)", (chunk,))
            row_id += 1
            remaining -= 1
        connection.commit()
        return connection.execute("SELECT count(*) FROM payload").fetchone()[0]


def _elapsed(callable_) -> float:
    started = time.perf_counter()
    callable_()
    return time.perf_counter() - started


def measure(mebibytes: int) -> dict[str, int | float]:
    with tempfile.TemporaryDirectory(prefix="backup-reader-cost-") as temporary:
        root = Path(temporary)
        source = root / "source.sqlite"
        store = root / "store"
        row_count = _build_database(source, mebibytes)
        generation = publish_generation(source, store)

        raw_open_seconds = _elapsed(
            lambda: sqlite3.connect(generation.as_uri() + "?mode=ro", uri=True).close()
        )

        def validated_open() -> None:
            with open_published_snapshot(store) as connection:
                assert connection.execute("SELECT count(*) FROM payload").fetchone()[0] == row_count

        validated_open_seconds = _elapsed(validated_open)
        return {
            "requested_mib": mebibytes,
            "generation_bytes": generation.stat().st_size,
            "rows": row_count,
            "raw_open_seconds": raw_open_seconds,
            "validated_open_seconds": validated_open_seconds,
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes-mib", nargs="+", type=int, default=[1, 8, 32])
    arguments = parser.parse_args()
    if not arguments.sizes_mib or any(size < 1 for size in arguments.sizes_mib):
        parser.error("sizes must be positive integers")
    print(json.dumps([measure(size) for size in arguments.sizes_mib], sort_keys=True))


if __name__ == "__main__":
    main()
