#!/usr/bin/env python3
"""Crash-boundary probe for a SQLite restore replacement sequence.

This is an isolated model of the current restore ordering, not a call into
KnowledgeStore.restore() and not a power-loss/durability test.
"""
from __future__ import annotations

import multiprocessing
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

CRASH_POINTS = (
    "before_safety_backup",
    "after_safety_backup",
    "after_staged_copy",
    "after_staged_verify",
    "after_checkpoint",
    "after_sidecar_cleanup",
    "after_replace",
)


def _make_database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE payload (value TEXT NOT NULL)")
        connection.execute("INSERT INTO payload(value) VALUES (?)", (value,))
        connection.commit()


def _backup(source: Path, destination: Path) -> None:
    with sqlite3.connect(source) as source_connection:
        with sqlite3.connect(destination) as destination_connection:
            source_connection.backup(destination_connection)


def _verify(path: Path) -> str:
    with sqlite3.connect(path) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if result is None or result[0] != "ok":
            raise RuntimeError(f"integrity_check failed for {path}: {result!r}")
        row = connection.execute("SELECT value FROM payload").fetchone()
        if row is None:
            raise RuntimeError(f"payload missing from {path}")
        return str(row[0])


def _pause_at(connection: Any, point: str) -> None:
    connection.send(point)
    if connection.recv() != "terminate":
        raise RuntimeError("unexpected parent response")


def _restore_worker(
    database_name: str,
    source_name: str,
    safety_name: str,
    crash_point: str,
    pipe: Any,
) -> None:
    database = Path(database_name)
    source = Path(source_name)
    safety = Path(safety_name)
    temporary: Path | None = None
    try:
        if _verify(source) != "new":
            raise RuntimeError("unexpected restore source content")
        _pause_at(pipe, "before_safety_backup")
        _backup(database, safety)
        _pause_at(pipe, "after_safety_backup")

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{database.name}.restore-",
            suffix=".sqlite3",
            dir=str(database.parent),
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        _backup(source, temporary)
        _pause_at(pipe, "after_staged_copy")
        if _verify(temporary) != "new":
            raise RuntimeError("staged content verification failed")
        _pause_at(pipe, "after_staged_verify")

        with sqlite3.connect(database) as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        _pause_at(pipe, "after_checkpoint")

        for suffix in ("-wal", "-shm", "-journal"):
            Path(str(database) + suffix).unlink(missing_ok=True)
        _pause_at(pipe, "after_sidecar_cleanup")

        os.replace(temporary, database)
        _pause_at(pipe, "after_replace")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        pipe.close()


def _run_case(root: Path, crash_point: str) -> dict[str, str | bool]:
    case = root / crash_point
    case.mkdir()
    database = case / "active.sqlite3"
    source = case / "restore-source.sqlite3"
    safety = case / "safety.sqlite3"
    _make_database(database, "old")
    _make_database(source, "new")

    context = multiprocessing.get_context("spawn")
    parent_pipe, child_pipe = context.Pipe()
    worker = context.Process(
        target=_restore_worker,
        args=(str(database), str(source), str(safety), crash_point, child_pipe),
    )
    worker.start()
    child_pipe.close()

    observed: list[str] = []
    while True:
        if not parent_pipe.poll(10):
            worker.terminate()
            worker.join(5)
            raise TimeoutError(f"worker did not reach {crash_point}; observed={observed}")
        point = parent_pipe.recv()
        observed.append(point)
        if point == crash_point:
            parent_pipe.send("terminate")
            worker.terminate()
            worker.join(5)
            break
        parent_pipe.send("continue")

    if worker.is_alive():
        worker.kill()
        worker.join(5)
    parent_pipe.close()
    if worker.exitcode is None or worker.exitcode == 0:
        raise RuntimeError(f"worker was not terminated at {crash_point}: {worker.exitcode}")

    active_value = _verify(database)
    safety_exists = safety.exists()
    safety_value = _verify(safety) if safety_exists else "absent"
    expected_active = "new" if crash_point == "after_replace" else "old"
    if active_value != expected_active:
        raise AssertionError(
            f"{crash_point}: active={active_value}, expected={expected_active}"
        )
    if safety_exists and safety_value != "old":
        raise AssertionError(
            f"{crash_point}: safety={safety_value}, expected old"
        )
    return {
        "crash_point": crash_point,
        "active": active_value,
        "safety": safety_value,
        "active_integrity": True,
        "safety_integrity": safety_exists,
        "worker_exitcode": str(worker.exitcode),
    }


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="humanity-os-restore-crash-") as temporary:
        root = Path(temporary)
        results = [_run_case(root, point) for point in CRASH_POINTS]
    for result in results:
        print(" ".join(f"{key}={value}" for key, value in result.items()))
    print(f"PASS: {len(results)} deterministic process-termination boundaries")
    print("LIMIT: process termination only; no power-cut or filesystem durability claim")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
