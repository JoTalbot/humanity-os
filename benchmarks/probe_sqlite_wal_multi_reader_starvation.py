"""Probe staggered SQLite WAL readers and checkpoint completion semantics.

Run with: python benchmarks/probe_sqlite_wal_multi_reader_starvation.py
This is a same-host, disposable research experiment, not a production SLO test.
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


def _wait_for_file(path: Path, process: subprocess.Popen[str], timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists() and time.monotonic() < deadline:
        if process.poll() is not None:
            error = process.stderr.read() if process.stderr else ""
            raise RuntimeError(f"reader exited before readiness: {error}")
        time.sleep(0.01)
    if not path.exists():
        raise TimeoutError(f"reader readiness timed out: {path.name}")


def _start_reader(database: Path, ready: Path, release: Path) -> subprocess.Popen[str]:
    return subprocess.Popen(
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


def _checkpoint(connection: sqlite3.Connection, mode: str, wal_path: Path) -> dict[str, int]:
    if mode not in {"PASSIVE", "TRUNCATE"}:
        raise ValueError("unsupported_checkpoint_mode")
    connection.execute("PRAGMA busy_timeout = 0")
    row = connection.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
    if row is None or len(row) != 3:
        raise RuntimeError("checkpoint returned an invalid status row")
    return {
        "busy": int(row[0]),
        "log_frames": int(row[1]),
        "checkpointed_frames": int(row[2]),
        "wal_bytes": wal_path.stat().st_size if wal_path.exists() else 0,
    }


def _finish_reader(process: subprocess.Popen[str]) -> None:
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired as error:
        process.kill()
        process.wait(timeout=5)
        raise TimeoutError("reader process did not exit after release") from error
    if process.returncode != 0:
        error = process.stderr.read() if process.stderr else ""
        raise RuntimeError(f"reader exited unsuccessfully: {error}")


def _publish_ready_file(ready: Path, payload: dict[str, Any]) -> None:
    """Publish a complete readiness payload with one atomic filesystem step.

    The parent treats path existence as the readiness signal, so the final
    path must never be visible while its JSON contents are still being written.
    """
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=ready.parent,
            prefix=f".{ready.name}.",
            suffix=".tmp",
            delete=False,
        ) as staged:
            temporary = Path(staged.name)
            staged.write(json.dumps(payload))
        os.replace(temporary, ready)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def hold_reader(database: Path, ready: Path, release: Path) -> int:
    connection = sqlite3.connect(database, timeout=1)
    try:
        connection.execute("BEGIN")
        snapshot = str(connection.execute("SELECT value FROM marker").fetchone()[0])
        _publish_ready_file(ready, {"pid": os.getpid(), "snapshot": snapshot})
        deadline = time.monotonic() + 15
        while not release.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        return 0 if release.exists() else 2
    finally:
        connection.rollback()
        connection.close()


def run_probe() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-multi-reader-") as directory:
        root = Path(directory)
        database = root / "multi-reader.sqlite"
        wal_path = Path(f"{database}-wal")
        reader_one_ready = root / "reader-one-ready.json"
        reader_two_ready = root / "reader-two-ready.json"
        reader_one_release = root / "reader-one-release"
        reader_two_release = root / "reader-two-release"
        reader_one: subprocess.Popen[str] | None = None
        reader_two: subprocess.Popen[str] | None = None

        writer = sqlite3.connect(database, timeout=1)
        try:
            writer.execute("PRAGMA journal_mode = WAL")
            writer.execute("PRAGMA wal_autocheckpoint = 0")
            writer.execute("CREATE TABLE marker (value TEXT NOT NULL)")
            writer.execute("INSERT INTO marker(value) VALUES ('generation-1')")
            writer.commit()

            reader_one = _start_reader(database, reader_one_ready, reader_one_release)
            _wait_for_file(reader_one_ready, reader_one, 5)
            first_reader = json.loads(reader_one_ready.read_text(encoding="utf-8"))

            writer.execute("UPDATE marker SET value = 'generation-2'")
            writer.commit()
            reader_two = _start_reader(database, reader_two_ready, reader_two_release)
            _wait_for_file(reader_two_ready, reader_two, 5)
            second_reader = json.loads(reader_two_ready.read_text(encoding="utf-8"))

            writer.execute("UPDATE marker SET value = 'generation-3'")
            writer.commit()

            with_both_readers = _checkpoint(writer, "TRUNCATE", wal_path)
            reader_one_release.touch()
            _finish_reader(reader_one)
            after_oldest_reader_exits = _checkpoint(writer, "TRUNCATE", wal_path)
            passive_with_newer_reader = _checkpoint(writer, "PASSIVE", wal_path)

            reader_two_release.touch()
            _finish_reader(reader_two)
            after_all_readers_exit = _checkpoint(writer, "TRUNCATE", wal_path)

            return {
                "result": "PASS",
                "sqlite_version": sqlite3.sqlite_version,
                "reader_processes_distinct": (
                    first_reader["pid"] != os.getpid()
                    and second_reader["pid"] != os.getpid()
                    and first_reader["pid"] != second_reader["pid"]
                ),
                "reader_one_snapshot": first_reader["snapshot"],
                "reader_two_snapshot": second_reader["snapshot"],
                "with_both_readers": with_both_readers,
                "after_oldest_reader_exits": after_oldest_reader_exits,
                "passive_with_newer_reader": passive_with_newer_reader,
                "after_all_readers_exit": after_all_readers_exit,
            }
        finally:
            reader_one_release.touch()
            reader_two_release.touch()
            for process in (reader_one, reader_two):
                if process is not None and process.poll() is None:
                    try:
                        _finish_reader(process)
                    except (RuntimeError, TimeoutError):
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
            parser.error("--hold-reader requires database, ready_file, and release_file")
        return hold_reader(Path(args.database), Path(args.ready_file), Path(args.release_file))

    result = run_probe()
    print(json.dumps(result, sort_keys=True))
    both = result["with_both_readers"]
    oldest_exited = result["after_oldest_reader_exits"]
    passive = result["passive_with_newer_reader"]
    final = result["after_all_readers_exit"]
    passed = (
        result["reader_processes_distinct"]
        and result["reader_one_snapshot"] == "generation-1"
        and result["reader_two_snapshot"] == "generation-2"
        and both["busy"] == 1
        and both["checkpointed_frames"] < both["log_frames"]
        and oldest_exited["busy"] == 1
        and oldest_exited["checkpointed_frames"] < oldest_exited["log_frames"]
        and passive["busy"] == 0
        and passive["checkpointed_frames"] < passive["log_frames"]
        and passive["wal_bytes"] > 0
        and final["busy"] == 0
        and final["log_frames"] == 0
        and final["checkpointed_frames"] == 0
        and final["wal_bytes"] == 0
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
