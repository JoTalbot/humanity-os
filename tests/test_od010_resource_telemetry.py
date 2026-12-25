"""Regression tests for the OD-010 cgroup mountinfo path decoder."""

from benchmarks.probe_od010_resource_telemetry import _unescape_mountinfo_path


def test_mountinfo_unescapes_linux_path_whitespace_and_backslash_sequences():
    encoded = r"/sys/fs/cgroup/tenant\\134blue\\040team\\011worker\\012leaf"
    expected = "/sys/fs/cgroup/tenant\\blue team\tworker\nleaf"
    assert _unescape_mountinfo_path(encoded) == expected


def test_mountinfo_does_not_expand_backslash_sequences_twice():
    encoded = r"/sys/fs/cgroup/tenant\\134040blue"
    assert _unescape_mountinfo_path(encoded) == "/sys/fs/cgroup/tenant\\040blue"
