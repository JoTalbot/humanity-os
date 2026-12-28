"""Tests for the directory-descriptor cleanup research prototype."""
import fcntl
import os
import uuid

import pytest


def _prototype():
    import benchmarks.probe_sqlite_backup_cleanup_dirfd as prototype

    return prototype


pytestmark = pytest.mark.skipif(
    os.name != "posix"
    or not hasattr(os, "O_DIRECTORY")
    or not hasattr(os, "O_NOFOLLOW"),
    reason="the prototype requires POSIX directory descriptors and O_NOFOLLOW",
)


def _stage_name():
    return f".backup-{uuid.uuid4().hex}.sqlite.staging"


def test_cleanup_stays_anchored_after_backup_path_is_replaced(tmp_path):
    prototype = _prototype()
    backup = tmp_path / "backup"
    backup.mkdir()
    attacker = tmp_path / "attacker"
    attacker.mkdir()
    attacker_file = attacker / "keep.txt"
    attacker_file.write_text("untouched", encoding="utf-8")

    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    backup_fd = -1
    try:
        backup_fd = prototype.open_backup_directory(parent_fd, "backup")
        name = _stage_name()
        stage_fd = os.open(name, os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=backup_fd)
        os.write(stage_fd, b"partial")
        os.close(stage_fd)

        pinned_name = tmp_path / "backup-pinned"
        os.rename(backup, pinned_name)
        backup.symlink_to(attacker, target_is_directory=True)

        result = prototype.cleanup_orphans_at(backup_fd)

        assert result == {"status": "cleaned", "removed": [name], "skipped": []}
        assert not (pinned_name / name).exists()
        assert attacker_file.read_text(encoding="utf-8") == "untouched"
        assert backup.is_symlink()
    finally:
        if backup_fd >= 0:
            os.close(backup_fd)
        os.close(parent_fd)


def test_cleanup_skips_symlinks_and_hardlinks(tmp_path):
    prototype = _prototype()
    backup = tmp_path / "backup"
    backup.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    backup_fd = -1
    try:
        backup_fd = prototype.open_backup_directory(parent_fd, "backup")
        symlink_name = _stage_name()
        (backup / symlink_name).symlink_to(outside)
        linked_name = _stage_name()
        original = backup / linked_name
        original.write_text("shared", encoding="utf-8")
        hardlink = tmp_path / "hardlink"
        os.link(original, hardlink)

        result = prototype.cleanup_orphans_at(backup_fd)

        assert result["status"] == "cleaned"
        assert result["removed"] == []
        assert set(result["skipped"]) == {symlink_name, linked_name}
        assert outside.read_text(encoding="utf-8") == "keep"
        assert original.read_text(encoding="utf-8") == "shared"
        assert hardlink.read_text(encoding="utf-8") == "shared"
    finally:
        if backup_fd >= 0:
            os.close(backup_fd)
        os.close(parent_fd)


def test_backup_directory_open_rejects_symlink_component(tmp_path):
    prototype = _prototype()
    target = tmp_path / "target"
    target.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(target, target_is_directory=True)
    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(OSError):
            prototype.open_backup_directory(parent_fd, "alias")
    finally:
        os.close(parent_fd)


def test_cleanup_refuses_hardlinked_maintenance_lock(tmp_path):
    prototype = _prototype()
    backup = tmp_path / "backup"
    backup.mkdir()
    external_lock = tmp_path / "external-lock"
    external_lock.write_text("preserve", encoding="utf-8")
    lock_path = backup / ".sqlite-backup-maintenance.lock"
    os.link(external_lock, lock_path)

    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    backup_fd = -1
    try:
        backup_fd = prototype.open_backup_directory(parent_fd, "backup")

        with pytest.raises(OSError):
            prototype.cleanup_orphans_at(backup_fd)

        assert lock_path.read_text(encoding="utf-8") == "preserve"
        assert external_lock.read_text(encoding="utf-8") == "preserve"
    finally:
        if backup_fd >= 0:
            os.close(backup_fd)
        os.close(parent_fd)


def test_cleanup_respects_existing_cooperating_lock(tmp_path):
    prototype = _prototype()
    backup = tmp_path / "backup"
    backup.mkdir()
    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    backup_fd = -1
    lock_fd = -1
    try:
        backup_fd = prototype.open_backup_directory(parent_fd, "backup")
        lock_fd = os.open(
            ".sqlite-backup-maintenance.lock",
            os.O_CREAT | os.O_RDWR,
            0o600,
            dir_fd=backup_fd,
        )
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        name = _stage_name()
        stage_fd = os.open(name, os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=backup_fd)
        os.close(stage_fd)

        result = prototype.cleanup_orphans_at(backup_fd)

        assert result == {"status": "busy", "removed": [], "skipped": []}
        assert os.stat(name, dir_fd=backup_fd, follow_symlinks=False)

        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        result = prototype.cleanup_orphans_at(backup_fd)
        assert result == {"status": "cleaned", "removed": [name], "skipped": []}
    finally:
        if lock_fd >= 0:
            os.close(lock_fd)
        if backup_fd >= 0:
            os.close(backup_fd)
        os.close(parent_fd)


def test_replaced_lock_path_splits_cooperating_writer_from_cleanup(tmp_path):
    """Document that flock protects an inode, not a replaceable pathname."""
    prototype = _prototype()
    backup = tmp_path / "backup"
    backup.mkdir()
    parent_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    backup_fd = -1
    writer_lock_fd = -1
    try:
        backup_fd = prototype.open_backup_directory(parent_fd, "backup")
        writer_lock_fd = os.open(
            prototype.LOCK_NAME,
            os.O_CREAT | os.O_RDWR,
            0o600,
            dir_fd=backup_fd,
        )
        fcntl.flock(writer_lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        # Simulate a directory mutator replacing the lock pathname while the
        # writer still holds the original inode open and locked.
        os.rename(
            prototype.LOCK_NAME,
            ".sqlite-backup-maintenance.lock.writer",
            src_dir_fd=backup_fd,
            dst_dir_fd=backup_fd,
        )
        name = _stage_name()
        stage_fd = os.open(
            name, os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=backup_fd
        )
        os.close(stage_fd)

        # cleanup_orphans_at() opens the new pathname and locks a different
        # inode, so it cannot observe the writer's lock on the renamed inode.
        result = prototype.cleanup_orphans_at(backup_fd)

        assert result == {"status": "cleaned", "removed": [name], "skipped": []}
        assert os.stat(
            ".sqlite-backup-maintenance.lock.writer",
            dir_fd=backup_fd,
            follow_symlinks=False,
        )
        assert os.fstat(writer_lock_fd).st_ino != os.stat(
            prototype.LOCK_NAME, dir_fd=backup_fd, follow_symlinks=False
        ).st_ino
    finally:
        if writer_lock_fd >= 0:
            fcntl.flock(writer_lock_fd, fcntl.LOCK_UN)
            os.close(writer_lock_fd)
        if backup_fd >= 0:
            os.close(backup_fd)
        os.close(parent_fd)
