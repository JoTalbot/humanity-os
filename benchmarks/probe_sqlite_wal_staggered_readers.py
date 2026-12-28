"""Measure PASSIVE WAL checkpoint progress as staggered reader snapshots release.

The fixture uses disposable SQLite files and independent reader processes. It
does not touch the application's configured database or change production policy.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def hold_reader(database: Path, ready_file: Path, release_file: Path) -> int:
    connection = sqlite3.connect(database, timeout=2)
    try:
        connection.execute("BEGIN")
        snapshot_rows = int(connection.execute("SELECT COUNT(*) FROM records").fetchone()[0])
        ready_file.write_text(
            json.dumps({"pid": os.getpid(), "snapshot_rows": snapshot_rows}),
            encoding="utf-8",
        )
        deadline = time.monotonic() + 30
        while not release_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        return 0 if release_file.exists() else 2
    finally:
        connection.rollback()
        connection.close()


def wait_for_reader(process: subprocess.Popen[str], ready_file: Path) -> dict[str, int]:
    deadline = time.monotonic() + 10
    while not ready_file.exists() and time.monotonic() < deadline:
        if process.poll() is not None:
            error = process.stderr.read() if process.stderr else ""
            raise RuntimeError(f"reader exited before pinning snapshot: {error}")
        time.sleep(0.01)
    if not ready_file.exists():
        raise TimeoutError("reader did not establish its snapshot")
    state = json.loads(ready_file.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("pid"), int):
        raise RuntimeError("reader readiness record is malformed")
    if not isinstance(state.get("snapshot_rows"), int):
        raise RuntimeError("reader snapshot row count is malformed")
    return state


def checkpoint(connection: sqlite3.Connection, wal_path: Path, alive: list[int]) -> dict[str, Any]:
    started = time.perf_counter()
    row = connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    elapsed = time.perf_counter() - started
    if row is None or len(row) != 3:
        raise RuntimeError("PASSIVE checkpoint returned an invalid status tuple")
    return {
        "alive_reader_indexes": alive,
        "busy": int(row[0]),
        "log_frames": int(row[1]),
        "checkpointed_frames": int(row[2]),
        "wal_bytes": wal_path.stat().st_size if wal_path.exists() else 0,
        "elapsed_seconds": elapsed,
    }


def run_probe(readers: int = 3, rows_per_stage: int = 200, payload_bytes: int = 128) -> dict[str, Any]:
    if isinstance(readers, bool) or not isinstance(readers, int) or not 2 <= readers <= 8:
        raise ValueError("readers must be an integer from 2 through 8")
    if isinstance(rows_per_stage, bool) or not isinstance(rows_per_stage, int) or rows_per_stage < 1:
        raise ValueError("rows_per_stage must be a positive integer")
    if isinstance(payload_bytes, bool) or not isinstance(payload_bytes, int) or not 1 <= payload_bytes <= 4096:
        raise ValueError("payload_bytes must be an integer from 1 through 4096")

    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-staggered-") as directory:
        root = Path(directory)
        database = root / "staggered-readers.sqlite"
        wal_path = Path(f"{database}-wal")
        writer = sqlite3.connect(database, timeout=2)
        children: list[tuple[subprocess.Popen[str], Path, Path, dict[str, int]]] = []
        samples: list[dict[str, Any]] = []
        try:
            journal_mode = str(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower()
            if journal_mode != "wal":
                raise RuntimeError(f"WAL mode unavailable; SQLite returned {journal_mode!r}")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            configured = int(writer.execute("PRAGMA wal_autocheckpoint").fetchone()[0])
            if configured != 0:
                raise RuntimeError("writer connection did not disable auto-checkpointing")
            writer.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
            payload = b"x" * payload_bytes
            writer.executemany(
                "INSERT INTO records(payload) VALUES (?)",
                [(payload,) for _ in range(rows_per_stage)],
            )
            writer.commit()
            expected_rows = rows_per_stage

            for index in range(readers):
                ready_file = root / f"reader-{index}.ready"
                release_file = root / f"reader-{index}.release"
                process = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "--hold-reader",
                     str(database), str(ready_file), str(release_file)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, text=True,
                )
                try:
                    state = wait_for_reader(process, ready_file)
                except Exception:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)
                    raise
                children.append((process, ready_file, release_file, state))
                if state["pid"] == os.getpid() or state["snapshot_rows"] != expected_rows:
                    raise RuntimeError("reader process identity or snapshot sequence is invalid")
                writer.executemany(
                    "INSERT INTO records(payload) VALUES (?)",
                    [(payload,) for _ in range(rows_per_stage)],
                )
                writer.commit()
                expected_rows += rows_per_stage

            alive = list(range(readers))
            samples.append(checkpoint(writer, wal_path, alive.copy()))
            checkpointed = samples[-1]["checkpointed_frames"]

            for index, (process, _ready, release_file, _state) in enumerate(children):
                release_file.touch()
                process.wait(timeout=10)
                if process.returncode != 0:
                    error = process.stderr.read() if process.stderr else ""
                    raise RuntimeError(f"reader {index} failed to release cleanly: {error}")
                alive.remove(index)
                # Keep at least one reader pinned for comparable frame counts.
                # Once the final reader exits, SQLite may reset the WAL; TRUNCATE
                # below records that terminal state separately.
                if alive:
                    sample = checkpoint(writer, wal_path, alive.copy())
                    if sample["checkpointed_frames"] < checkpointed:
                        raise RuntimeError("checkpointed frame count moved backwards")
                    checkpointed = sample["checkpointed_frames"]
                    samples.append(sample)

            final = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if final is None or len(final) != 3:
                raise RuntimeError("TRUNCATE checkpoint returned an invalid status tuple")
            final_wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
            final_rows = int(writer.execute("SELECT COUNT(*) FROM records").fetchone()[0])
            result = {
                "sqlite_version": sqlite3.sqlite_version,
                "reader_count": readers,
                "rows_per_stage": rows_per_stage,
                "payload_bytes": payload_bytes,
                "wal_autocheckpoint": configured,
                "reader_snapshots": [entry[3]["snapshot_rows"] for entry in children],
                "distinct_reader_processes": len({entry[3]["pid"] for entry in children}) == readers,
                "checkpoint_samples": samples,
                "final_rows": final_rows,
                "expected_final_rows": expected_rows,
                "truncate_busy": int(final[0]),
                "truncate_log_frames": int(final[1]),
                "truncate_checkpointed_frames": int(final[2]),
                "final_wal_bytes": final_wal_bytes,
            }
            if final_rows != expected_rows or final[0] != 0 or final_wal_bytes != 0:
                raise RuntimeError("final row-count or WAL truncation invariant failed")
            return result
        finally:
            for process, _ready, release_file, _state in children:
                release_file.touch()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            writer.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readers", type=int, default=3)
    parser.add_argument("--rows-per-stage", type=int, default=200)
    parser.add_argument("--payload-bytes", type=int, default=128)
    parser.add_argument("--hold-reader", action="store_true")
    parser.add_argument("database", nargs="?")
    parser.add_argument("ready_file", nargs="?")
    parser.add_argument("release_file", nargs="?")
    args = parser.parse_args()
    if args.hold_reader:
        if not args.database or not args.ready_file or not args.release_file:
            parser.error("--hold-reader requires database, ready_file, and release_file")
        return hold_reader(Path(args.database), Path(args.ready_file), Path(args.release_file))
    result = run_probe(args.readers, args.rows_per_stage, args.payload_bytes)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
