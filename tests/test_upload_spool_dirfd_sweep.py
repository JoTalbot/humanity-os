from __future__ import annotations

import os
from pathlib import Path

import pytest

from research_prototypes import upload_spool_dirfd_sweep as sweep


def _spool(directory: Path, name: str, *, mtime: float) -> Path:
    path = directory / name
    path.write_bytes(b"staged")
    os.utime(path, (mtime, mtime))
    return path


def test_dirfd_sweep_removes_only_old_matching_regular_files(tmp_path: Path) -> None:
    old = _spool(tmp_path, "humanity-upload-old.part", mtime=10)
    recent = _spool(tmp_path, "humanity-upload-recent.part", mtime=95)
    unrelated = _spool(tmp_path, "notes.part", mtime=1)
    nested = tmp_path / "humanity-upload-directory.part"
    nested.mkdir()

    result = sweep.sweep_orphaned_spools_dirfd(
        tmp_path, older_than_seconds=30, now=100
    )

    assert result.removed == 1
    assert result.skipped_recent == 1
    assert result.skipped_non_regular == 1
    assert result.vanished == 0
    assert not old.exists()
    assert recent.exists()
    assert unrelated.exists()
    assert nested.is_dir()


def test_dirfd_sweep_does_not_follow_symlink_entries(tmp_path: Path) -> None:
    target = _spool(tmp_path, "valuable.txt", mtime=1)
    link = tmp_path / "humanity-upload-link.part"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")

    result = sweep.sweep_orphaned_spools_dirfd(
        tmp_path, older_than_seconds=1, now=100
    )

    assert result.removed == 0
    assert result.skipped_non_regular == 1
    assert target.read_bytes() == b"staged"
    assert link.is_symlink()


def test_open_directory_descriptor_survives_root_path_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "spool"
    root.mkdir()
    old_entry = _spool(root, "humanity-upload-old.part", mtime=1)
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_entry = _spool(outside, "humanity-upload-outside.part", mtime=1)
    moved_root = tmp_path / "spool-moved"
    original_listdir = os.listdir
    replaced = False

    def replace_path_after_open(path: int | str | bytes) -> list[str]:
        nonlocal replaced
        if isinstance(path, int) and not replaced:
            root.rename(moved_root)
            root.symlink_to(outside, target_is_directory=True)
            replaced = True
        return original_listdir(path)

    monkeypatch.setattr(os, "listdir", replace_path_after_open)
    result = sweep.sweep_orphaned_spools_dirfd(
        root, older_than_seconds=1, now=100
    )

    assert replaced
    assert result.removed == 1
    assert not (moved_root / old_entry.name).exists()
    assert outside_entry.exists()
    assert root.is_symlink()


def test_dirfd_sweep_rejects_missing_and_symlink_roots(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must exist"):
        sweep.sweep_orphaned_spools_dirfd(
            tmp_path / "missing", older_than_seconds=1, now=100
        )

    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable on this platform")
    with pytest.raises(ValueError, match="real directory"):
        sweep.sweep_orphaned_spools_dirfd(
            alias, older_than_seconds=1, now=100
        )


@pytest.mark.parametrize("value", [0, -1, True, float("inf"), float("nan")])
def test_invalid_age_threshold_fails_before_sweeping(
    tmp_path: Path, value: float
) -> None:
    old = _spool(tmp_path, "humanity-upload-old.part", mtime=1)
    with pytest.raises(ValueError, match="finite positive"):
        sweep.sweep_orphaned_spools_dirfd(
            tmp_path, older_than_seconds=value, now=100
        )
    assert old.exists()
