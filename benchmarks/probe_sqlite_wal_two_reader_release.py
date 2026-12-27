"""Research probe for staggered cross-process WAL reader release."""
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
        snapshot = str(cursor.fetchone()[0])
        ready_file.write_text(
            json.dumps({"pid": os.getpid(), "snapshot": snapshot}),
            encoding="utf-8",
        )
        deadline = time.monotonic() + 20
        while not release_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        return 0 if release_file.exists() else 2
    finally:
        if cursor is not None:
            cursor.close()
        connection.rollback()
        connection.close()


def run_probe() -> dict[str, int | bool | str]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-readers-") as directory:
        root = Path(directory)
        database = root / "two-readers.sqlite"
        writer = sqlite3.connect(database, timeout=1)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE marker (value TEXT NOT NULL)")
        writer.execute("INSERT INTO marker(value) VALUES ('seed')")
        writer.commit()
        writer.execute("UPDATE marker SET value = 'generation-2'")
        writer.commit()
        wal = Path(f"{database}-wal")
        if not wal.exists() or wal.stat().st_size == 0:
            raise RuntimeError("probe precondition failed: seed WAL is absent")

        readers: list[tuple[subprocess.Popen[str], Path, Path]] = []
        try:
            for index in range(2):
                ready = root / f"reader-{index}.json"
                release = root / f"release-{index}"
                process = subprocess.Popen(
                    [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "--hold-reader",
                        str(database),
                        str(ready),
                        str(release),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                readers.append((process, ready, release))

            deadline = time.monotonic() + 8
            while not all(ready.exists() for _, ready, _ in readers):
                exited = [
                    (process, ready)
                    for process, ready, _ in readers
                    if process.poll() is not None
                ]
                if exited:
                    process, _ = exited[0]
                    error = process.stderr.read() if process.stderr else ""
                    raise RuntimeError(f"reader exited before ready: {error}")
                if time.monotonic() >= deadline:
                    raise RuntimeError("both reader processes did not become ready")
                time.sleep(0.01)

            states = [
                json.loads(ready.read_text(encoding="utf-8"))
                for _, ready, _ in readers
            ]
            writer.execute("UPDATE marker SET value = 'generation-3'")
            writer.commit()
            writer.execute("PRAGMA busy_timeout=0")
            wal_size_before = wal.stat().st_size

            first = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if first is None:
                raise RuntimeError("initial checkpoint returned no status row")

            readers[0][2].touch()
            readers[0][0].wait(timeout=5)
            if readers[0][0].returncode != 0:
                error = readers[0][0].stderr.read() if readers[0][0].stderr else ""
                raise RuntimeError(f"first reader failed to exit: {error}")

            second = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if second is None:
                raise RuntimeError("checkpoint with second reader returned no row")
            wal_size_after_one_exit = wal.stat().st_size if wal.exists() else 0

            readers[1][2].touch()
            readers[1][0].wait(timeout=5)
            if readers[1][0].returncode != 0:
                error = readers[1][0].stderr.read() if readers[1][0].stderr else ""
                raise RuntimeError(f"second reader failed to exit: {error}")

            final = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if final is None:
                raise RuntimeError("final checkpoint returned no status row")
            wal_size_after_all_exit = wal.stat().st_size if wal.exists() else 0

            return {
                "reader_processes_distinct": (
                    len({state["pid"] for state in states}) == 2
                    and all(state["pid"] != os.getpid() for state in states)
                ),
                "reader_snapshots": ",".join(state["snapshot"] for state in states),
                "initial_busy": int(first[0]),
                "initial_log_frames": int(first[1]),
                "initial_checkpointed_frames": int(first[2]),
                "second_busy": int(second[0]),
                "second_log_frames": int(second[1]),
                "second_checkpointed_frames": int(second[2]),
                "wal_preserved_after_one_exit": (
                    wal_size_after_one_exit >= wal_size_before > 0
                ),
                "final_busy": int(final[0]),
                "final_log_frames": int(final[1]),
                "final_checkpointed_frames": int(final[2]),
                "wal_truncated_after_all_exit": wal_size_after_all_exit == 0,
            }
        finally:
            for process, _, release in readers:
                release.touch()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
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
        result["reader_processes_distinct"]
        and result["reader_snapshots"] == "generation-2,generation-2"
        and result["initial_busy"] == 1
        and result["initial_log_frames"] > result["initial_checkpointed_frames"]
        and result["second_busy"] == 1
        and result["second_log_frames"] > result["second_checkpointed_frames"]
        and result["wal_preserved_after_one_exit"]
        and result["final_busy"] == 0
        and result["final_log_frames"] == 0
        and result["final_checkpointed_frames"] == 0
        and result["wal_truncated_after_all_exit"]
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
