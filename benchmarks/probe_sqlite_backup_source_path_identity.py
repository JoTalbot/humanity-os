"""Probe SQLite source-path identity across a symlink replacement.

Research-only POSIX/Linux experiment. Run:
    python benchmarks/probe_sqlite_backup_source_path_identity.py
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path


def _make_database(path: Path, marker: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE marker (value TEXT NOT NULL)")
        connection.execute("INSERT INTO marker(value) VALUES (?)", (marker,))


def _make_wal_database(path: Path, marker: str) -> sqlite3.Connection:
    """Create a committed WAL row and keep the writer open to retain sidecars."""
    connection = sqlite3.connect(path)
    mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()
    if mode is None or str(mode[0]).lower() != "wal":
        connection.close()
        raise RuntimeError("SQLite did not enable WAL mode")
    connection.execute("CREATE TABLE marker (value TEXT NOT NULL)")
    connection.execute("INSERT INTO marker(value) VALUES (?)", (marker,))
    connection.commit()
    return connection


def _read_backup(source_uri: str) -> str:
    with (
        sqlite3.connect(source_uri, uri=True) as source,
        sqlite3.connect(":memory:") as snapshot,
    ):
        source.backup(snapshot)
        row = snapshot.execute("SELECT value FROM marker").fetchone()
    if row is None:
        raise RuntimeError("source snapshot has no marker")
    return str(row[0])


def _run_wal_sidecar_probe(root: Path) -> dict[str, object]:
    original = root / "wal-original.db"
    replacement = root / "wal-replacement.db"
    alias = root / "wal-source.db"
    original_writer = _make_wal_database(original, "original-wal")
    replacement_writer = _make_wal_database(replacement, "replacement-wal")
    alias.symlink_to(original)
    descriptor = -1
    try:
        resolved = alias.resolve(strict=True)
        descriptor = os.open(
            resolved,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        alias.unlink()
        alias.symlink_to(replacement)

        path_result = _read_backup(f"{alias.as_uri()}?mode=ro")
        pinned = Path(f"/proc/self/fd/{descriptor}")
        descriptor_result = _read_backup(f"{pinned.as_uri()}?mode=ro")
        return {
            "path_reopened_after_swap": path_result,
            "descriptor_pinned_after_swap": descriptor_result,
            "path_open_followed_replacement": path_result == "replacement-wal",
            "descriptor_open_kept_original": descriptor_result == "original-wal",
            "original_wal_sidecar_present": Path(f"{original}-wal").exists(),
            "replacement_wal_sidecar_present": Path(f"{replacement}-wal").exists(),
        }
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        original_writer.close()
        replacement_writer.close()


def run_probe() -> dict[str, object]:
    if os.name != "posix" or not Path("/proc/self/fd").is_dir():
        raise RuntimeError("probe requires POSIX and Linux procfs /proc/self/fd")

    with tempfile.TemporaryDirectory(prefix="sqlite-source-identity-") as directory:
        root = Path(directory)
        original = root / "original.db"
        replacement = root / "replacement.db"
        alias = root / "source.db"
        _make_database(original, "original-inode")
        _make_database(replacement, "replacement-inode")
        alias.symlink_to(original)

        resolved = alias.resolve(strict=True)
        before = resolved.stat()
        descriptor = os.open(
            resolved,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            alias.unlink()
            alias.symlink_to(replacement)

            path_result = _read_backup(f"{alias.as_uri()}?mode=ro")
            pinned_path = Path(f"/proc/self/fd/{descriptor}")
            pinned_result = _read_backup(f"{pinned_path.as_uri()}?mode=ro")
            after = os.fstat(descriptor)

            return {
                "research_only": True,
                "filesystem": "POSIX with Linux procfs",
                "preflight_target": str(resolved.name),
                "path_reopened_after_swap": path_result,
                "descriptor_pinned_after_swap": pinned_result,
                "descriptor_identity_stable": (
                    before.st_dev == after.st_dev
                    and before.st_ino == after.st_ino
                ),
                "path_open_followed_replacement": path_result == "replacement-inode",
                "descriptor_open_kept_original": pinned_result == "original-inode",
                "wal_sidecar_probe": _run_wal_sidecar_probe(root),
                "limitations": [
                    "WAL sidecar result is specific to this Linux/Python/SQLite build.",
                    "Does not cover Windows, network filesystems, or power loss.",
                    "A pinned descriptor does not establish authorization or trust.",
                    "Production integration needs a reviewed descriptor-relative open policy.",
                    "SHM contention, concurrent checkpointing, and hostile directory replacement need separate tests.",
                ],
            }
        finally:
            os.close(descriptor)


if __name__ == "__main__":
    result = run_probe()
    print(json.dumps(result, indent=2, sort_keys=True))
