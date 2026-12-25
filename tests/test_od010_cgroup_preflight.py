"""Focused regressions for OD-010 cgroup mount-path attribution."""
from pathlib import Path

from benchmarks.probe_od010_resource_telemetry import (
    _resolve_cgroup_mount_leaf,
    _unescape_mountinfo_path,
)


def test_mountinfo_octal_backslash_decodes_to_one_character() -> None:
    decoded = _unescape_mountinfo_path(r"/sys/fs/cgroup/team\134worker")
    assert decoded == "/sys/fs/cgroup/team\\worker"


def test_membership_at_visible_mount_root_is_not_a_leaf(tmp_path: Path) -> None:
    leaf, status = _resolve_cgroup_mount_leaf(
        "/delegated", "/delegated", str(tmp_path)
    )
    assert leaf is None
    assert status == "membership-is-visible-cgroup-mount-root"


def test_membership_maps_relative_to_mount_root(tmp_path: Path) -> None:
    expected = tmp_path / "nested" / "worker"
    expected.mkdir(parents=True)

    leaf, status = _resolve_cgroup_mount_leaf(
        "/delegated/nested/worker", "/delegated", str(tmp_path)
    )

    assert leaf == expected.resolve()
    assert status == "resolved-current-process-cgroup-v2-leaf"


def test_membership_outside_mount_root_is_rejected(tmp_path: Path) -> None:
    leaf, status = _resolve_cgroup_mount_leaf(
        "/other/worker", "/delegated", str(tmp_path)
    )
    assert leaf is None
    assert status == "membership-outside-visible-cgroup-mount-root"
