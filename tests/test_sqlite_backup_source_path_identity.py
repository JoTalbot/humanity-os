"""Adversarial regressions for SQLite backup source-path replacement."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

from benchmarks.probe_sqlite_backup_source_path_identity import (
    _make_database,
    _make_wal_database,
    _read_backup,
)


@pytest.mark.skipif(
    os.name != "posix" or not Path("/proc/self/fd").is_dir(),
    reason="requires POSIX and Linux procfs",
)
def test_descriptor_pins_preflight_inode_across_symlink_replacement() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        original = root / "original.db"
        replacement = root / "replacement.db"
        alias = root / "source.db"
        _make_database(original, "original-inode")
        _make_database(replacement, "replacement-inode")
        alias.symlink_to(original)

        resolved = alias.resolve(strict=True)
        descriptor = os.open(
            resolved,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            alias.unlink()
            alias.symlink_to(replacement)

            assert _read_backup(f"{alias.as_uri()}?mode=ro") == "replacement-inode"
            pinned = Path(f"/proc/self/fd/{descriptor}")
            assert _read_backup(f"{pinned.as_uri()}?mode=ro") == "original-inode"
        finally:
            os.close(descriptor)


@pytest.mark.skipif(
    os.name != "posix" or not Path("/proc/self/fd").is_dir(),
    reason="requires POSIX and Linux procfs",
)
def test_descriptor_pinned_backup_resolves_original_wal_sidecar_after_swap() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        original = root / "original-wal.db"
        replacement = root / "replacement-wal.db"
        alias = root / "source-wal.db"
        original_writer = _make_wal_database(original, "original-wal")
        replacement_writer = _make_wal_database(replacement, "replacement-wal")
        descriptor = -1
        try:
            alias.symlink_to(original)
            resolved = alias.resolve(strict=True)
            descriptor = os.open(
                resolved,
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
            )
            alias.unlink()
            alias.symlink_to(replacement)

            assert Path(f"{original}-wal").exists()
            assert Path(f"{replacement}-wal").exists()
            assert _read_backup(f"{alias.as_uri()}?mode=ro") == "replacement-wal"
            pinned = Path(f"/proc/self/fd/{descriptor}")
            assert _read_backup(f"{pinned.as_uri()}?mode=ro") == "original-wal"
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            original_writer.close()
            replacement_writer.close()


def test_probe_helpers_use_sqlite_online_backup_api() -> None:
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "source.db"
        _make_database(database, "stable")
        assert _read_backup(f"{database.as_uri()}?mode=ro") == "stable"
