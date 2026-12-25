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
    encoded = r"/sys/fs/cgroup/tenant\\134blue\\040team\\011worker\\012leaf"
    expected = "/sys/fs/cgroup/tenant\\\\blue team\\tworker\\nleaf"
    assert _unescape_mountinfo_path(encoded) == expected


def test_mountinfo_does_not_expand_backslash_sequences_twice():
    encoded = r"/sys/fs/cgroup/tenant\\134040blue"
    assert _unescape_mountinfo_path(encoded) == "/sys/fs/cgroup/tenant\\\\040blue"
