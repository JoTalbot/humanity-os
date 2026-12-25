"""Regression tests for the OD-010 cgroup mountinfo path decoder."""

import importlib.util
from pathlib import Path

_MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_od010_resource_telemetry.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "probe_od010_resource_telemetry", _MODULE_PATH
)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
_unescape_mountinfo_path = _MODULE._unescape_mountinfo_path


def test_mountinfo_unescapes_linux_path_whitespace_and_backslash_sequences():
    encoded = r"/sys/fs/cgroup/tenant\134blue\040team\011worker\012leaf"
    expected = "/sys/fs/cgroup/tenant\\blue team\tworker\nleaf"
    assert _unescape_mountinfo_path(encoded) == expected


def test_mountinfo_does_not_expand_backslash_sequences_twice():
    encoded = r"/sys/fs/cgroup/tenant\134040blue"
    assert _unescape_mountinfo_path(encoded) == "/sys/fs/cgroup/tenant\\040blue"


def _mountinfo_line(root: str, mount_point: Path) -> str:
    slash = chr(92)
    encoded = str(mount_point).replace(slash, slash + "134").replace(" ", slash + "040")
    return f"29 23 0:26 {root} {encoded} rw - cgroup2 cgroup rw"


def test_cgroup_membership_maps_through_non_root_mount_root(tmp_path):
    mount_point = tmp_path / ("cgroup" + chr(92) + "blue team")
    leaf = mount_point / "tenant" / "worker"
    leaf.mkdir(parents=True)
    mountinfo = _mountinfo_line("/delegated/tenant", mount_point)

    resolved, status = _MODULE._resolve_cgroup_v2_leaf(
        "/delegated/tenant/worker", mountinfo
    )

    assert resolved == leaf.resolve()
    assert status == "resolved-current-process-cgroup-v2-leaf"


def test_cgroup_membership_outside_mount_root_is_not_attributed(tmp_path):
    mount_point = tmp_path / "cgroup"
    mount_point.mkdir()
    mountinfo = _mountinfo_line("/delegated/tenant", mount_point)

    resolved, status = _MODULE._resolve_cgroup_v2_leaf(
        "/delegated/other/worker", mountinfo
    )

    assert resolved is None
    assert status == "cgroup-v2-membership-does-not-map-to-visible-mount"


def test_cgroup_membership_rejects_parent_traversal(tmp_path):
    mount_point = tmp_path / "cgroup"
    mount_point.mkdir()
    mountinfo = _mountinfo_line("/", mount_point)

    resolved, status = _MODULE._resolve_cgroup_v2_leaf(
        "/tenant/../outside", mountinfo
    )

    assert resolved is None
    assert status == "cgroup-v2-membership-path-invalid"


def test_cgroup_membership_rejects_symlink_escape_from_mount(tmp_path):
    mount_point = tmp_path / "cgroup"
    outside = tmp_path / "outside"
    (outside / "worker").mkdir(parents=True)
    mount_point.mkdir()
    (mount_point / "tenant").symlink_to(outside, target_is_directory=True)
    mountinfo = _mountinfo_line("/", mount_point)

    resolved, status = _MODULE._resolve_cgroup_v2_leaf(
        "/tenant/worker", mountinfo
    )

    assert resolved is None
    assert status == "cgroup-v2-membership-does-not-map-to-visible-mount"
