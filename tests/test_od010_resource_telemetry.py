from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_od010_resource_telemetry.py"
)
SPEC = importlib.util.spec_from_file_location("od010_resource_telemetry", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
telemetry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(telemetry)


class CgroupMountResolutionTests(unittest.TestCase):
    def _proc_reads(self, membership: str, mount_root: str, mount_point: Path):
        original_read_text = Path.read_text
        mountinfo = (
            f"29 23 0:26 {mount_root} {mount_point} rw,nosuid,nodev "
            "- cgroup2 cgroup rw\n"
        )

        def read_text(path: Path, *args, **kwargs) -> str:
            if path == Path("/proc/self/cgroup"):
                return f"0::{membership}\n"
            if path == Path("/proc/self/mountinfo"):
                return mountinfo
            return original_read_text(path, *args, **kwargs)

        return patch.object(Path, "read_text", read_text)

    def test_rejects_non_root_delegated_mount_root_as_experiment_leaf(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            mount_point = Path(temporary)
            with self._proc_reads("/tenant", "/tenant", mount_point):
                leaf, status = telemetry._current_cgroup_v2_leaf()

        self.assertIsNone(leaf)
        self.assertEqual(
            status,
            "current-process-is-at-visible-cgroup2-mount-root-not-a-dedicated-leaf",
        )

    def test_resolves_child_below_delegated_mount_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            mount_point = Path(temporary)
            child = mount_point / "worker"
            child.mkdir()
            with self._proc_reads("/tenant/worker", "/tenant", mount_point):
                leaf, status = telemetry._current_cgroup_v2_leaf()

        self.assertEqual(leaf, child.resolve())
        self.assertEqual(status, "resolved-current-process-cgroup-v2-leaf")

    def test_mountinfo_backslash_escape_decodes_to_one_backslash(self) -> None:
        self.assertEqual(
            telemetry._unescape_mountinfo_path(r"/mnt/a\\134040b"),
            r"/mnt/a\\040b",
        )


if __name__ == "__main__":
    unittest.main()
