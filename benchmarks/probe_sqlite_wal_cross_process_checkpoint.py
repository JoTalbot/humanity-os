"""Research probe for WAL checkpoint blocking across independent processes."""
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


def hold_reader(database: Path, ready_file: Path, release_file: Path) -> int:
    connection = sqlite3.connect(database, timeout=1)
    cursor = None
    try:
        connection.execute("BEGIN")
        cursor = connection.execute("SELECT value FROM marker")
        value = str(cursor.fetchone()[0])
        ready_file.write_text(
            json.dumps({"pid": os.getpid(), "snapshot": value}),
            encoding="utf-8",
        )
        deadline = time.monotonic() + 15
        while not release_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        return 0 if release_file.exists() else 2
    finally:
        if cursor is not None:
            cursor.close()
        connection.rollback()
        connection.close()


def read_marker(database: Path) -> str:
    connection = sqlite3.connect(database, timeout=1)
    try:
        return str(connection.execute("SELECT value FROM marker").fetchone()[0])
    finally:
        connection.close()


def run_probe() -> dict[str, int | bool | str]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-process-") as directory:
        root = Path(directory)
        database = root / "cross-process.sqlite"
        ready_file = root / "reader-ready.json"
        release_file = root / "release-reader"

        writer = sqlite3.connect(database, timeout=1)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE marker (value TEXT NOT NULL)")
        writer.execute("INSERT INTO marker(value) VALUES ('seed-1')")
        writer.commit()
        writer.execute("UPDATE marker SET value = 'seed-2'")
        writer.commit()
        wal = Path(f"{database}-wal")
        if not wal.exists() or wal.stat().st_size == 0:
            raise RuntimeError("probe precondition failed: seed WAL is absent")

        reader = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--hold-reader",
                str(database),
                str(ready_file),
                str(release_file),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 5
            while not ready_file.exists() and time.monotonic() < deadline:
                if reader.poll() is not None:
                    error = reader.stderr.read() if reader.stderr else ""
                    raise RuntimeError(f"reader exited before ready: {error}")
                time.sleep(0.01)
            if not ready_file.exists():
                raise RuntimeError("reader process did not establish its snapshot")

            reader_state = json.loads(ready_file.read_text(encoding="utf-8"))
            writer.execute("UPDATE marker SET value = 'new-generation'")
            writer.commit()
            wal_size_before = wal.stat().st_size
            writer.execute("PRAGMA busy_timeout=0")
            first = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if first is None:
                raise RuntimeError("checkpoint returned no status row")
            wal_size_after = wal.stat().st_size if wal.exists() else 0
            writer_snapshot = read_marker(database)

            release_file.touch()
            reader.wait(timeout=5)
            if reader.returncode != 0:
                error = reader.stderr.read() if reader.stderr else ""
                raise RuntimeError(f"reader did not exit cleanly: {error}")

            retry = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if retry is None:
                raise RuntimeError("retry checkpoint returned no status row")
            wal_size_after_retry = wal.stat().st_size if wal.exists() else 0
            return {
                "reader_process_distinct": reader_state["pid"] != __import__("os").getpid(),
                "reader_snapshot": reader_state["snapshot"],
                "writer_snapshot": writer_snapshot,
                "first_busy": int(first[0]),
                "first_log_frames": int(first[1]),
                "first_checkpointed_frames": int(first[2]),
                "wal_preserved_during_busy": wal_size_after >= wal_size_before > 0,
                "retry_busy": int(retry[0]),
                "retry_log_frames": int(retry[1]),
                "retry_checkpointed_frames": int(retry[2]),
                "wal_truncated_after_reader_exit": wal_size_after_retry == 0,
            }
        finally:
            release_file.touch()
            try:
                reader.wait(timeout=5)
            except subprocess.TimeoutExpired:
                reader.kill()
                reader.wait(timeout=5)
            writer.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hold-reader", action="store_true")
    parser.add_argument("database", nargs="?")
    parser.add_argument("ready_file", nargs="?")
    parser.add_argument("release_file", nargs="?")
    args = parser.parse_args()
    if args.hold_reader:
        if not args.database or not args.ready_file or not args.release_file:
            parser.error(
                "--hold-reader requires database, ready_file, and release_file"
            )
        return hold_reader(
            Path(args.database), Path(args.ready_file), Path(args.release_file)
        )

    result = run_probe()
    print(json.dumps(result, sort_keys=True))
    passed = (
        result["reader_process_distinct"]
        and result["reader_snapshot"] == "seed-2"
        and result["writer_snapshot"] == "new-generation"
        and result["first_busy"] == 1
        and result["first_log_frames"] > result["first_checkpointed_frames"]
        and result["wal_preserved_during_busy"]
        and result["retry_busy"] == 0
        and result["retry_log_frames"] == 0
        and result["retry_checkpointed_frames"] == 0
        and result["wal_truncated_after_reader_exit"]
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
