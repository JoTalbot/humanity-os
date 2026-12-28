"""Crash-boundary probe for SQLite backup publication strategies.

Research harness only. It intentionally terminates a child process during
sqlite3.Connection.backup() to compare direct-to-final and staged publication.

Run: python benchmarks/probe_sqlite_backup_crash_boundaries.py
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

EXIT_AFTER_PROGRESS = 73


def create_source(path: Path, rows: int, payload_bytes: int) -> None:
    payload = "z" * payload_bytes
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE records (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO records(payload) VALUES (?)",
            ((payload,) for _ in range(rows)),
        )


def worker(source: Path, final: Path, strategy: str) -> None:
    staging: Path | None = None
    if strategy == "direct":
        descriptor = os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        destination = final
    else:
        descriptor, name = tempfile.mkstemp(
            prefix=f".{final.name}.staging-", dir=final.parent
        )
        os.close(descriptor)
        staging = Path(name)
        destination = staging

    source_connection = sqlite3.connect(source)
    target_connection = sqlite3.connect(destination)

    def terminate_during_copy(status: int, remaining: int, total: int) -> None:
        if remaining > 0:
            # Bypass Python cleanup handlers to model abrupt process death.
            os._exit(EXIT_AFTER_PROGRESS)

    source_connection.backup(
        target_connection, pages=64, progress=terminate_during_copy
    )
    target_connection.close()
    source_connection.close()

    if staging is not None:
        os.link(staging, final)
        staging.unlink()


def inspect_database(path: Path) -> dict[str, object]:
    if not path.exists():
        return {"exists": False}
    try:
        with sqlite3.connect(path) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            count = connection.execute("SELECT count(*) FROM records").fetchone()[0]
        return {"exists": True, "integrity": integrity, "rows": count}
    except sqlite3.Error as exc:
        return {
            "exists": True,
            "open_error": type(exc).__name__,
            "detail": str(exc)[:160],
        }


def run_crash_case(root: Path, strategy: str, source: Path, expected_rows: int):
    final = root / f"{strategy}-crash.sqlite"
    completed = subprocess.run(
        [
            sys.executable, str(Path(__file__).resolve()), "--worker",
            str(source), str(final), strategy,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    leftovers = sorted(
        path.name for path in root.glob(f".{final.name}.staging-*")
    )
    observed = inspect_database(final)
    complete = (
        observed.get("integrity") == "ok"
        and observed.get("rows") == expected_rows
    )
    return {
        "strategy": strategy,
        "child_exit_code": completed.returncode,
        "expected_crash_exit_code": EXIT_AFTER_PROGRESS,
        "final_path": observed,
        "final_is_complete": complete,
        "staging_leftovers": leftovers,
    }


def run_no_overwrite_case(root: Path, source: Path) -> dict[str, object]:
    final = root / "existing.sqlite"
    sentinel = b"existing-backup-must-not-be-replaced"
    final.write_bytes(sentinel)
    descriptor, name = tempfile.mkstemp(
        prefix=".existing.sqlite.staging-", dir=root
    )
    os.close(descriptor)
    staging = Path(name)
    try:
        with sqlite3.connect(source) as source_connection, sqlite3.connect(staging) as target:
            source_connection.backup(target)
        try:
            os.link(staging, final)
            outcome = "unexpected-publication"
        except FileExistsError:
            outcome = "rejected-existing-destination"
    finally:
        staging.unlink(missing_ok=True)
    return {
        "outcome": outcome,
        "existing_bytes_preserved": final.read_bytes() == sentinel,
        "staging_removed": not staging.exists(),
    }


def main() -> None:
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        worker(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])
        return

    rows = 12000
    payload_bytes = 1024
    with tempfile.TemporaryDirectory(prefix="sqlite-backup-crash-") as directory:
        root = Path(directory)
        source = root / "source.sqlite"
        create_source(source, rows, payload_bytes)
        results = [
            run_crash_case(root, "direct", source, rows),
            run_crash_case(root, "staged", source, rows),
        ]
        no_overwrite = run_no_overwrite_case(root, source)
        passed = (
            all(item["child_exit_code"] == EXIT_AFTER_PROGRESS for item in results)
            and results[0]["final_path"]["exists"]
            and not results[0]["final_is_complete"]
            and not results[1]["final_path"]["exists"]
            and any(
                name.startswith(".staged-crash.sqlite.staging-")
                for name in results[1]["staging_leftovers"]
            )
            and no_overwrite["outcome"] == "rejected-existing-destination"
            and no_overwrite["existing_bytes_preserved"]
            and no_overwrite["staging_removed"]
        )
        print(json.dumps({
            "result": "PASS" if passed else "FAIL",
            "environment": {
                "python": sys.version.split()[0],
                "sqlite": sqlite3.sqlite_version,
                "rows": rows,
                "payload_bytes": payload_bytes,
                "termination": "os._exit from SQLite backup progress callback",
            },
            "crash_cases": results,
            "no_overwrite_case": no_overwrite,
            "interpretation": (
                "Synthetic abrupt-process-exit experiment only. It does not model "
                "power loss, kernel crash, filesystem durability, or production load."
            ),
        }, indent=2))
        if not passed:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
