from __future__ import annotations

import os
from pathlib import Path

import pytest

from research_prototypes.upload_spool_orphan_sweep import sweep_orphaned_spools


def _spool(directory: Path, name: str, *, mtime: float) -> Path:
    path = directory / name
    path.write_bytes(b"staged")
    os.utime(path, (mtime, mtime))
    return path


def test_sweep_removes_only_old_matching_regular_files(tmp_path: Path) -> None:
    old = _spool(tmp_path, "humanity-upload-old.part", mtime=10)
    recent = _spool(tmp_path, "humanity-upload-recent.part", mtime=95)
    unrelated = _spool(tmp_path, "notes.part", mtime=1)
    result = sweep_orphaned_spools(tmp_path, older_than_seconds=30, now=100)
    assert result.removed == 1
    assert result.skipped_recent == 1
    assert result.skipped_non_regular == 0
    assert result.vanished == 0
    assert not old.exists()
    assert recent.exists()
    assert unrelated.exists()


def test_sweep_does_not_follow_or_remove_symlinks(tmp_path: Path) -> None:
    target = _spool(tmp_path, "valuable.txt", mtime=1)
    link = tmp_path / "humanity-upload-link.part"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    result = sweep_orphaned_spools(tmp_path, older_than_seconds=1, now=100)
    assert result.removed == 0
    assert result.skipped_non_regular == 1
    assert target.read_bytes() == b"staged"
    assert link.is_symlink()


def test_sweep_does_not_recurse_into_directories(tmp_path: Path) -> None:
    nested = tmp_path / "humanity-upload-nested.part"
    nested.mkdir()
    _spool(nested, "humanity-upload-child.part", mtime=1)
    result = sweep_orphaned_spools(tmp_path, older_than_seconds=1, now=100)
    assert result.removed == 0
    assert result.skipped_non_regular == 1
    assert (nested / "humanity-upload-child.part").exists()


@pytest.mark.parametrize("value", [0, -1, True, float("inf"), float("nan")])
def test_invalid_age_threshold_fails_before_sweeping(tmp_path: Path, value) -> None:
    old = _spool(tmp_path, "humanity-upload-old.part", mtime=1)
    with pytest.raises(ValueError, match="finite positive"):
        sweep_orphaned_spools(tmp_path, older_than_seconds=value, now=100)
    assert old.exists()


def test_missing_or_symlink_directory_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must exist"):
        sweep_orphaned_spools(tmp_path / "missing", older_than_seconds=1, now=100)
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable on this platform")
    with pytest.raises(ValueError, match="real directory"):
        sweep_orphaned_spools(alias, older_than_seconds=1, now=100)
