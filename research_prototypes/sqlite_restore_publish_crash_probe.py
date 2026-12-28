"""Process-crash probe for SQLite restore publication ordering.

This is a disposable research harness, not production restore code.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

CRASH_POINTS = (
    "before_checkpoint",
    "after_checkpoint",
    "after_sidecar_cleanup",
    "after_replace",
)
_EXIT_CODES = {
    "before_checkpoint": 31,
    "after_checkpoint": 33,
    "after_sidecar_cleanup": 34,
    "after_replace": 35,
}


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=2)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    return connection


def _worker(target: Path, staged: Path, crash_point: str | None) -> int:
    old = _connect(target)
    old.execute("CREATE TABLE IF NOT EXISTS marker(value TEXT NOT NULL)")
    old.execute("DELETE FROM marker")
    old.execute("INSERT INTO marker(value) VALUES ('old-generation')")
    old.commit()

    new = _connect(staged)
    new.execute("CREATE TABLE marker(value TEXT NOT NULL)")
    new.execute("INSERT INTO marker(value) VALUES ('new-generation')")
    new.commit()
    new.close()
    with staged.open("rb") as staged_file:
        os.fsync(staged_file.fileno())

    if crash_point == "before_checkpoint":
        os._exit(_EXIT_CODES[crash_point])

    checkpoint = old.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    if checkpoint is None or checkpoint[0] != 0:
        old.close()
        return 2
    old.close()

    if crash_point == "after_checkpoint":
        os._exit(_EXIT_CODES[crash_point])

    for suffix in ("-wal", "-shm"):
        try:
            Path(f"{target}{suffix}").unlink()
        except FileNotFoundError:
            pass

    if crash_point == "after_sidecar_cleanup":
        os._exit(_EXIT_CODES[crash_point])

    os.replace(staged, target)
    if crash_point == "after_replace":
        os._exit(_EXIT_CODES[crash_point])

    directory_fd = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    return 0


def run_case(crash_point: str | None) -> dict[str, str | int | bool]:
    if crash_point not in (*CRASH_POINTS, None):
        raise ValueError("unknown crash point")
    with tempfile.TemporaryDirectory(prefix="sqlite-restore-publish-") as directory:
        root = Path(directory)
        target = root / "target.sqlite"
        staged = root / "staged.sqlite"
        command = [
            sys.executable,
            "-m",
            "research_prototypes.sqlite_restore_publish_crash_probe",
            "--worker",
            str(target),
            str(staged),
            crash_point or "none",
        ]
        completed = subprocess.run(
            command,
            cwd=Path(__file__).resolve().parents[1],
            check=False,
            timeout=15,
        )
        expected_code = _EXIT_CODES.get(crash_point, 0)
        connection = sqlite3.connect(target)
        try:
            marker = connection.execute("SELECT value FROM marker").fetchone()[0]
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            connection.close()
        return {
            "crash_point": crash_point or "none",
            "exit_code": completed.returncode,
            "expected_exit_code": expected_code,
            "marker": marker,
            "integrity": integrity,
            "expected_generation": (
                "new-generation"
                if crash_point in ("after_replace", None)
                else "old-generation"
            ),
            "passed": completed.returncode == expected_code
            and marker == ("new-generation" if crash_point == "after_replace" or crash_point is None else "old-generation")
            and integrity == "ok",
        }


def run_matrix() -> list[dict[str, str | int | bool]]:
    return [run_case(point) for point in CRASH_POINTS] + [run_case(None)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=3, metavar=("TARGET", "STAGED", "CRASH_POINT"))
    args = parser.parse_args()
    if args.worker:
        target, staged, point = args.worker
        return _worker(Path(target), Path(staged), None if point == "none" else point)
    results = run_matrix()
    for result in results:
        print(result)
    return 0 if all(result["passed"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
