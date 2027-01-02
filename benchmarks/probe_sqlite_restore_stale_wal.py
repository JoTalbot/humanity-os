"""Research probe: stale SQLite WAL sidecars can contaminate a replaced database."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import tempfile
from pathlib import Path


def create_wal_database(path: Path, value: str) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA wal_autocheckpoint=0")
    connection.execute("CREATE TABLE IF NOT EXISTS marker (value TEXT NOT NULL)")
    connection.execute("DELETE FROM marker")
    connection.execute("INSERT INTO marker(value) VALUES (?)", (value,))
    connection.commit()
    return connection


def checkpoint_and_close(connection: sqlite3.Connection) -> None:
    result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    if result is None or result[0] != 0:
        raise RuntimeError(f"checkpoint did not complete: {result!r}")
    connection.close()


def remove_sidecars(database: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{database}{suffix}")
        try:
            sidecar.unlink()
        except FileNotFoundError:
            pass


def read_marker(database: Path) -> str:
    connection = sqlite3.connect(database)
    try:
        return str(connection.execute("SELECT value FROM marker").fetchone()[0])
    finally:
        connection.close()


def probe_reader_blocked_checkpoint(root: Path) -> dict[str, bool]:
    database = root / "reader-blocked.sqlite"
    writer = create_wal_database(database, "old-generation")
    reader = sqlite3.connect(database)
    reader.execute("BEGIN")
    reader.execute("SELECT value FROM marker").fetchone()
    writer.execute("UPDATE marker SET value = ?", ("pending-generation",))
    writer.commit()
    wal = Path(f"{database}-wal")
    wal_size_before = wal.stat().st_size

    try:
        checkpoint_and_close(writer)
    except RuntimeError as error:
        checkpoint_rejected = "checkpoint did not complete" in str(error)
    else:
        checkpoint_rejected = False

    wal_preserved = wal.exists() and wal.stat().st_size >= wal_size_before
    reader.rollback()
    reader.close()
    if checkpoint_rejected:
        checkpoint_and_close(writer)
    else:
        writer.close()
    remove_sidecars(database)
    return {
        "reader_blocked_checkpoint_rejected": checkpoint_rejected,
        "reader_blocked_wal_preserved": wal_preserved,
    }


def run_probe() -> dict[str, str | bool]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-restore-") as directory:
        root = Path(directory)
        target, staged = root / "unsafe.sqlite", root / "unsafe-staged.sqlite"
        old_writer = create_wal_database(target, "old-generation")
        staged_writer = create_wal_database(staged, "new-generation")
        checkpoint_and_close(staged_writer)
        stale_wal = Path(f"{target}-wal")
        if not stale_wal.exists() or stale_wal.stat().st_size == 0:
            raise RuntimeError("probe precondition failed: no pending old WAL")
        os.replace(staged, target)
        unsafe_observed = read_marker(target)
        old_writer.close()
        remove_sidecars(target)

        safe_target, safe_staged = root / "safe.sqlite", root / "safe-staged.sqlite"
        old_writer = create_wal_database(safe_target, "old-generation")
        staged_writer = create_wal_database(safe_staged, "new-generation")
        checkpoint_and_close(staged_writer)
        checkpoint_and_close(old_writer)
        remove_sidecars(safe_target)
        os.replace(safe_staged, safe_target)
        safe_observed = read_marker(safe_target)
        sidecars_absent = not Path(f"{safe_target}-wal").exists() and not Path(
            f"{safe_target}-shm"
        ).exists()
        return {
            "unsafe_observed": unsafe_observed,
            "safe_observed": safe_observed,
            "unsafe_replayed_stale_wal": unsafe_observed == "old-generation",
            "safe_sidecars_absent": sidecars_absent,
            **probe_reader_blocked_checkpoint(root),
        }


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    result = run_probe()
    print(json.dumps(result, sort_keys=True))
    return (
        0
        if result["unsafe_replayed_stale_wal"]
        and result["safe_observed"] == "new-generation"
        and result["safe_sidecars_absent"]
        and result["reader_blocked_checkpoint_rejected"]
        and result["reader_blocked_wal_preserved"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
