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
    (leaf / "memory.peak").write_text("8192")
    (leaf / "cgroup.procs").write_text("4242\n")
    cgroup = "0::/job\n"
    mountinfo = f"29 23 0:26 / {mount} rw,nosuid,nodev - cgroup2 cgroup rw\n"
    return leaf / "memory.peak", cgroup, mountinfo


def _check(peak: Path, cgroup: str, mountinfo: str, **kwargs):
    return MODULE.cgroup_peak_preflight(
        str(peak),
        cgroup_text=cgroup,
        mountinfo_text=mountinfo,
        cgroup_procs_text="4242\n",
        pid=4242,
        **kwargs,
    )


def test_preflight_accepts_matching_non_root_leaf(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    path, reason = _check(peak, cgroup, mountinfo)
    assert path == peak.resolve()
    assert reason == "verified-current-process-cgroup-v2-leaf"


def test_preflight_rejects_unconfigured_path():
    path, reason = MODULE.cgroup_peak_preflight(
        None, cgroup_text="0::/job\n", mountinfo_text=""
    )
    assert path is None
    assert reason == "not-configured"


def test_preflight_requires_absolute_path(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    path, reason = MODULE.cgroup_peak_preflight(
        "relative/memory.peak",
        cgroup_text=cgroup,
        mountinfo_text=mountinfo,
    )
    assert path is None
    assert reason == "configured-path-must-be-absolute"


def test_preflight_rejects_wrong_leaf(tmp_path):
    peak, _, mountinfo = _fixture(tmp_path)
    path, reason = _check(peak, "0::/other\n", mountinfo)
    assert path is None
    assert reason == "configured-path-does-not-match-current-cgroup-v2-leaf"


def test_preflight_rejects_missing_membership_directory(tmp_path):
    peak, _, mountinfo = _fixture(tmp_path)
    path, reason = _check(peak, "0::/missing\n", mountinfo)
    assert path is None
    assert reason == "cgroup-v2-membership-or-mount-resolution-failed"


def test_preflight_rejects_mount_root(tmp_path):
    mount = tmp_path / "cg"
    mount.mkdir()
    (mount / "memory.current").write_text("1")
    (mount / "memory.peak").write_text("2")
    (mount / "cgroup.procs").write_text("4242\n")
    mountinfo = f"29 23 0:26 / {mount} rw - cgroup2 cgroup rw\n"
    path, reason = _check(mount / "memory.peak", "0::/\n", mountinfo)
    assert path is None
    assert reason == "refusing-cgroup-mount-root"


def test_preflight_rejects_ambiguous_unified_membership(tmp_path):
    peak, _, mountinfo = _fixture(tmp_path)
    path, reason = _check(peak, "0::/job\n0::/other\n", mountinfo)
    assert path is None
    assert reason == "unified-cgroup-membership-missing-or-ambiguous"


def test_preflight_rejects_missing_cgroup2_mount(tmp_path):
    peak, cgroup, _ = _fixture(tmp_path)
    path, reason = _check(
        peak, cgroup, "1 2 0:1 / /sys rw - tmpfs tmpfs rw\n"
    )
    assert path is None
    assert reason == "cgroup2-mount-missing-or-ambiguous"


def test_preflight_rejects_multiple_cgroup2_mounts(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    path, reason = _check(peak, cgroup, mountinfo + mountinfo)
    assert path is None
    assert reason == "cgroup2-mount-missing-or-ambiguous"


def test_preflight_translates_mount_root(tmp_path):
    mount = tmp_path / "cg"
    leaf = mount / "nested" / "job"
    leaf.mkdir(parents=True)
    (leaf / "memory.current").write_text("5")
    (leaf / "memory.peak").write_text("10")
    (leaf / "cgroup.procs").write_text("4242\n")
    mountinfo = f"29 23 0:26 /slice {mount} rw - cgroup2 cgroup rw\n"
    path, reason = _check(
        leaf / "memory.peak",
        "0::/slice/nested/job\n",
        mountinfo,
    )
    assert path == (leaf / "memory.peak").resolve()
    assert reason == "verified-current-process-cgroup-v2-leaf"


def test_preflight_decodes_mountinfo_escaped_mountpoint(tmp_path):
    mount = tmp_path / "cg with space"
    leaf = mount / "job"
    leaf.mkdir(parents=True)
    (leaf / "memory.current").write_text("5")
    (leaf / "memory.peak").write_text("10")
    (leaf / "cgroup.procs").write_text("4242\n")
    escaped_mount = str(mount).replace(" ", r"\040")
    mountinfo = f"29 23 0:26 / {escaped_mount} rw - cgroup2 cgroup rw\n"
    path, reason = _check(leaf / "memory.peak", "0::/job\n", mountinfo)
    assert path == (leaf / "memory.peak").resolve()
    assert reason == "verified-current-process-cgroup-v2-leaf"


def test_preflight_rejects_membership_outside_mount_root(tmp_path):
    peak, _, _ = _fixture(tmp_path)
    mount = peak.parent.parent
    mountinfo = f"29 23 0:26 /slice {mount} rw - cgroup2 cgroup rw\n"
    path, reason = _check(peak, "0::/outside/job\n", mountinfo)
    assert path is None
    assert reason == "membership-outside-cgroup2-mount-root"


def test_preflight_rejects_leaf_symlink_escape(tmp_path):
    mount = tmp_path / "cg"
    mount.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "memory.current").write_text("5")
    (outside / "memory.peak").write_text("10")
    (outside / "cgroup.procs").write_text("4242\n")
    (mount / "job").symlink_to(outside, target_is_directory=True)
    mountinfo = f"29 23 0:26 / {mount} rw - cgroup2 cgroup rw\n"
    path, reason = _check(
        outside / "memory.peak", "0::/job\n", mountinfo
    )
    assert path is None
    assert reason == "resolved-leaf-escapes-cgroup2-mount"


def test_preflight_rejects_memory_current_symlink_escape(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    current = peak.with_name("memory.current")
    current.unlink()
    outside = tmp_path / "outside.current"
    outside.write_text("4096")
    current.symlink_to(outside)
    path, reason = _check(peak, cgroup, mountinfo)
    assert path is None
    assert reason == "cgroup-membership-or-current-file-escapes-leaf"


def test_preflight_rejects_invalid_memory_counters(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    peak.with_name("memory.current").write_text("not-a-counter")
    path, reason = _check(peak, cgroup, mountinfo)
    assert path is None
    assert reason == "cgroup-v2-membership-or-mount-resolution-failed"


def test_preflight_rejects_negative_memory_counters(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    peak.write_text("-1")
    path, reason = _check(peak, cgroup, mountinfo)
    assert path is None
    assert reason == "cgroup-memory-counters-invalid"


def test_preflight_requires_current_pid_membership(tmp_path):
    peak, cgroup, mountinfo = _fixture(tmp_path)
    path, reason = MODULE.cgroup_peak_preflight(
        str(peak),
        cgroup_text=cgroup,
        mountinfo_text=mountinfo,
        cgroup_procs_text="9999\n",
        pid=4242,
    )
    assert path is None
    assert reason == "current-process-not-listed-in-cgroup-leaf"


class _PeakFileDescriptor:
    """Model one FD's resettable memory.peak view for deterministic unit tests."""

    def __init__(self, initial: int, reset_value: int):
        self.value = str(initial)
        self.reset_value = reset_value
        self.position = 0
        self.write_count = 0

    def seek(self, offset: int):
        self.position = offset

    def read(self) -> str:
        value = self.value[self.position :]
        self.position = len(self.value)
        return value

    def write(self, value: str) -> int:
        self.value = str(self.reset_value)
        self.position = len(self.value)
        self.write_count += 1
        return len(value)

    def flush(self):
        pass


def test_memory_peak_reset_reads_back_through_same_descriptor():
    handle = _PeakFileDescriptor(initial=8192, reset_value=4096)
    peak_before, reset_value, verified = MODULE._reset_peak_fd(
        handle, before_current=4096
    )
    assert peak_before == 8192
    assert reset_value == 4096
    assert verified is True
    assert handle.write_count == 1


def test_memory_peak_noop_reset_is_not_verified():
    handle = _PeakFileDescriptor(initial=8192, reset_value=8192)
    peak_before, reset_value, verified = MODULE._reset_peak_fd(
        handle, before_current=4096
    )
    assert peak_before == 8192
    assert reset_value == 8192
    assert verified is False
    assert handle.write_count == 1
