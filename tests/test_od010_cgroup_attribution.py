"""Fail-closed cgroup-v2 attribution tests for the OD-010 telemetry probe."""
from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_od010_resource_telemetry.py"
)
SPEC = importlib.util.spec_from_file_location("od010_resource_telemetry", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def _fixture(tmp_path: Path):
    mount = tmp_path / "cg"
    leaf = mount / "job"
    leaf.mkdir(parents=True)
    (leaf / "memory.current").write_text("4096")
    peak = leaf / "memory.peak"
    peak.write_text("8192")
    cgroup = "0::/job\n"
    mountinfo = (
        f"29 23 0:26 / {mount} rw,nosuid,nodev - cgroup2 cgroup rw\n"
    )
    return peak, cgroup, mountinfo


def test_cgroup_preflight_accepts_matching_non_root_leaf(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text=cgroup, mountinfo_text=mountinfo
    )
    assert result["eligible"] is True
    assert result["reason"] == "current-process-cgroup-v2-leaf-verified"


def test_cgroup_preflight_rejects_unconfigured_path():
    assert MODULE.cgroup_peak_preflight(None)["reason"] == "not-configured"


def test_cgroup_preflight_rejects_relative_path(tmp_path):
    _, cgroup, mountinfo = _fixture(tmp_path)
    result = MODULE.cgroup_peak_preflight(
        "cg/job/memory.peak", cgroup_text=cgroup, mountinfo_text=mountinfo
    )
    assert result["reason"] == "configured-path-must-be-absolute"


def test_cgroup_preflight_rejects_other_leaf(tmp_path):
    peak, _, mountinfo = _fixture(tmp_path)
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text="0::/other\n", mountinfo_text=mountinfo
    )
    assert result["eligible"] is False
    assert result["reason"] == (
        "configured-peak-does-not-match-current-process-cgroup"
    )


def test_cgroup_preflight_rejects_missing_membership_directory(tmp_path):
    peak, _, mountinfo = _fixture(tmp_path)
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text="0::/missing\n", mountinfo_text=mountinfo
    )
    assert result["eligible"] is False
    assert result["reason"] == "cgroup-preflight-unavailable-or-invalid"


def test_cgroup_preflight_rejects_root_cgroup(tmp_path):
    mount = tmp_path / "cg"
    mount.mkdir()
    (mount / "memory.current").write_text("1")
    peak = mount / "memory.peak"
    peak.write_text("2")
    mountinfo = f"29 23 0:26 / {mount} rw - cgroup2 cgroup rw\n"
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text="0::/\n", mountinfo_text=mountinfo
    )
    assert result["eligible"] is False
    assert result["reason"] == "root-cgroup-is-not-an-isolated-leaf"


def test_cgroup_preflight_rejects_ambiguous_membership(tmp_path):
    peak, _, mountinfo = _fixture(tmp_path)
    result = MODULE.cgroup_peak_preflight(
        str(peak),
        cgroup_text="0::/job\n0::/other\n",
        mountinfo_text=mountinfo,
    )
    assert result["eligible"] is False
    assert result["reason"] == "unified-cgroup-membership-missing-or-ambiguous"


def test_cgroup_preflight_rejects_missing_cgroup2_mount(tmp_path):
    peak, cgroup, _ = _fixture(tmp_path)
    result = MODULE.cgroup_peak_preflight(
        str(peak),
        cgroup_text=cgroup,
        mountinfo_text="1 2 0:1 / /sys rw - tmpfs tmpfs rw\n",
    )
    assert result["eligible"] is False
    assert result["reason"] == "cgroup2-mount-missing-or-ambiguous"


def test_cgroup_preflight_rejects_membership_outside_mount_root(tmp_path):
    peak, _, _ = _fixture(tmp_path)
    mountinfo = (
        f"29 23 0:26 /slice {peak.parent.parent} rw - cgroup2 cgroup rw\n"
    )
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text="0::/other/job\n", mountinfo_text=mountinfo
    )
    assert result["eligible"] is False
    assert result["reason"] == "membership-outside-cgroup2-mount-root"


def test_cgroup_preflight_rejects_missing_memory_current(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    peak.with_name("memory.current").unlink()
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text=cgroup, mountinfo_text=mountinfo
    )
    assert result["eligible"] is False
    assert result["reason"] == "memory.current-missing"


def test_cgroup_preflight_rejects_non_peak_file(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    other = peak.with_name("memory.max")
    other.write_text("max")
    result = MODULE.cgroup_peak_preflight(
        str(other), cgroup_text=cgroup, mountinfo_text=mountinfo
    )
    assert result["eligible"] is False
    assert result["reason"] == "configured-path-is-not-memory.peak"


def test_cgroup_preflight_translates_mount_root(tmp_path):
    mount = tmp_path / "cg"
    leaf = mount / "nested" / "job"
    leaf.mkdir(parents=True)
    (leaf / "memory.current").write_text("5")
    peak = leaf / "memory.peak"
    peak.write_text("10")
    mountinfo = f"29 23 0:26 /slice {mount} rw - cgroup2 cgroup rw\n"
    result = MODULE.cgroup_peak_preflight(
        str(peak),
        cgroup_text="0::/slice/nested/job\n",
        mountinfo_text=mountinfo,
    )
    assert result["eligible"] is True


def test_cgroup_preflight_unescapes_mountinfo_paths(tmp_path):
    mount = tmp_path / "cg with space"
    leaf = mount / "job"
    leaf.mkdir(parents=True)
    (leaf / "memory.current").write_text("5")
    peak = leaf / "memory.peak"
    peak.write_text("10")
    escaped_mount = str(mount).replace(" ", "\\040")
    mountinfo = f"29 23 0:26 / {escaped_mount} rw - cgroup2 cgroup rw\n"
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text="0::/job\n", mountinfo_text=mountinfo
    )
    assert result["eligible"] is True


def test_cgroup_preflight_rejects_memory_current_symlink_escape(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    current = peak.with_name("memory.current")
    current.unlink()
    outside = tmp_path / "outside.current"
    outside.write_text("4096")
    current.symlink_to(outside)
    result = MODULE.cgroup_peak_preflight(
        str(peak), cgroup_text=cgroup, mountinfo_text=mountinfo
    )
    assert result["eligible"] is False
    assert result["reason"] == (
        "memory.current-does-not-match-current-process-cgroup"
    )
