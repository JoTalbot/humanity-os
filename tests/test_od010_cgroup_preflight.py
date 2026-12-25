"""Focused regressions for OD-010 cgroup mount-path attribution."""
import importlib.util
from pathlib import Path

_PROBE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_od010_resource_telemetry.py"
)
_PROBE_SPEC = importlib.util.spec_from_file_location(
    "probe_od010_resource_telemetry", _PROBE_PATH
)
assert _PROBE_SPEC is not None
assert _PROBE_SPEC.loader is not None
_PROBE = importlib.util.module_from_spec(_PROBE_SPEC)
_PROBE_SPEC.loader.exec_module(_PROBE)

_resolve_cgroup_mount_leaf = _PROBE._resolve_cgroup_mount_leaf
_unescape_mountinfo_path = _PROBE._unescape_mountinfo_path


def test_mountinfo_octal_backslash_decodes_to_one_character() -> None:
    decoded = _unescape_mountinfo_path(r"/sys/fs/cgroup/team\\134worker")
    assert decoded == "/sys/fs/cgroup/team\\\\worker"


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
