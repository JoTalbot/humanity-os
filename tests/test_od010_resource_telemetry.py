"""Regression tests for the OD-010 cgroup mountinfo path decoder."""

import importlib.util
import json
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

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
    leaf = mount_point / "worker"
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



class _FakePeakHandle:
    def __init__(self, peak: int, current: int, *, no_op_write: bool = False):
        self.peak = peak
        self.current = current
        self.no_op_write = no_op_write
        self.seek_calls = 0
        self.write_calls = 0

    def seek(self, offset: int):
        assert offset == 0
        self.seek_calls += 1

    def read(self) -> str:
        return str(self.peak) + chr(10)

    def write(self, value: str) -> int:
        self.write_calls += 1
        if not self.no_op_write:
            self.peak = self.current
        return len(value)

    def flush(self):
        return None


def test_memory_peak_reset_is_verified_through_same_file_descriptor():
    handle = _FakePeakHandle(peak=200, current=100)

    peak_before, reset_value, reset = _MODULE._reset_cgroup_peak_handle(
        handle, before_current=100
    )

    assert peak_before == 200
    assert reset_value == 100
    assert reset is True
    assert handle.seek_calls == 3
    assert handle.write_calls == 1


def test_memory_peak_no_op_reset_is_not_accepted():
    handle = _FakePeakHandle(peak=200, current=100, no_op_write=True)

    peak_before, reset_value, reset = _MODULE._reset_cgroup_peak_handle(
        handle, before_current=100
    )

    assert peak_before == 200
    assert reset_value == 200
    assert reset is False


def test_cgroup_membership_equal_to_delegated_mount_root_is_not_a_leaf(tmp_path):
    mount_point = tmp_path / "delegated"
    mount_point.mkdir()
    mountinfo = _mountinfo_line("/delegated/tenant", mount_point)

    resolved, status = _MODULE._resolve_cgroup_v2_leaf(
        "/delegated/tenant", mountinfo
    )

    assert resolved is None
    assert status == "current-process-is-in-visible-cgroup-root-not-a-dedicated-leaf"


def test_cgroup_membership_equal_to_global_mount_root_is_not_a_leaf(tmp_path):
    mount_point = tmp_path / "cgroup"
    mount_point.mkdir()
    mountinfo = _mountinfo_line("/", mount_point)

    resolved, status = _MODULE._resolve_cgroup_v2_leaf("/", mountinfo)

    assert resolved is None
    assert status == "current-process-is-in-visible-cgroup-root-not-a-dedicated-leaf"



def test_cgroup_membership_with_multiple_distinct_mount_views_is_ambiguous(tmp_path):
    first_mount = tmp_path / "first"
    second_mount = tmp_path / "second"
    first_leaf = first_mount / "tenant" / "worker"
    second_leaf = second_mount / "delegated" / "tenant" / "worker"
    first_leaf.mkdir(parents=True)
    second_leaf.mkdir(parents=True)
    mountinfo = "\n".join(
        (
            _mountinfo_line("/delegated", first_mount),
            _mountinfo_line("/", second_mount),
        )
    )

    resolved, status = _MODULE._resolve_cgroup_v2_leaf(
        "/delegated/tenant/worker", mountinfo
    )

    assert resolved is None
    assert status == "cgroup-v2-membership-maps-to-multiple-visible-leaves"


def test_visible_mount_root_invalidates_other_valid_mount_view(tmp_path):
    root_view = tmp_path / "root-view"
    mapped_view = tmp_path / "mapped-view"
    root_view.mkdir()
    (mapped_view / "delegated" / "tenant").mkdir(parents=True)
    mountinfo = "\n".join(
        (
            _mountinfo_line("/delegated/tenant", root_view),
            _mountinfo_line("/", mapped_view),
        )
    )

    resolved, status = _MODULE._resolve_cgroup_v2_leaf(
        "/delegated/tenant", mountinfo
    )

    assert resolved is None
    assert status == "current-process-is-in-visible-cgroup-root-not-a-dedicated-leaf"


def test_run_one_success_reports_child_telemetry_and_removes_raw_file(monkeypatch):
    payload = {
        "accepted": True,
        "input_bytes": 7,
        "canonical_bytes": 7,
        "sha256": "a" * 64,
        "peak_rss_bytes": 4096,
        "peak_rss_raw": 4,
        "peak_rss_raw_unit": "kibibytes",
        "cpu_user_microseconds": 120,
        "cpu_system_microseconds": 30,
    }
    observed = {}

    def fake_run(command, **kwargs):
        raw_path = Path(command[-1])
        observed["raw_path"] = raw_path
        observed["raw_bytes"] = raw_path.read_bytes()
        observed["timeout"] = kwargs["timeout"]
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(payload) + "\n", stderr=""
        )

    monkeypatch.setattr(_MODULE.subprocess, "run", fake_run)

    result = _MODULE.run_one("python", "small-object", b'{"x":1}', repeat=2)

    assert observed["raw_bytes"] == b'{"x":1}'
    assert observed["timeout"] == 60
    assert result["accepted"] is True
    assert result["measurement_outcome"] == "child-completed"
    assert result["peak_rss_bytes"] == 4096
    assert result["cpu_user_microseconds"] == 120
    assert result["cpu_system_microseconds"] == 30
    assert not observed["raw_path"].exists()


def test_run_one_timeout_is_a_bounded_rejection_and_cleans_up(monkeypatch):
    observed = {}

    def fake_run(command, **kwargs):
        observed["raw_path"] = Path(command[-1])
        observed["timeout"] = kwargs["timeout"]
        raise subprocess.TimeoutExpired(command, timeout=kwargs["timeout"])

    monkeypatch.setattr(_MODULE.subprocess, "run", fake_run)

    result = _MODULE.run_one("javascript", "slow-case", b'{"x":1}', repeat=0)

    assert observed["timeout"] == 60
    assert result["accepted"] is False
    assert result["measurement_outcome"] == "subprocess-timeout"
    assert result["error_tail"] == "timeout"
    assert result["elapsed_ms"] == 60000
    assert not observed["raw_path"].exists()


def test_run_one_nonzero_child_exit_preserves_context_and_cleans_up(monkeypatch):
    observed = {}

    def fake_run(command, **kwargs):
        observed["raw_path"] = Path(command[-1])
        return SimpleNamespace(
            returncode=2, stdout="", stderr="synthetic parser rejection"
        )

    monkeypatch.setattr(_MODULE.subprocess, "run", fake_run)

    result = _MODULE.run_one("python", "invalid-case", b"{", repeat=1)

    assert result["accepted"] is False
    assert result["measurement_outcome"] == "child-exit-nonzero"
    assert result["error_tail"] == "synthetic parser rejection"
    assert "raw_path" in observed
    assert not observed["raw_path"].exists()


def test_run_one_broken_start_barrier_does_not_launch_child_and_cleans_up(monkeypatch):
    observed = {}
    original_named_temp_file = _MODULE.tempfile.NamedTemporaryFile

    class BrokenBarrier:
        def wait(self, timeout):
            raise threading.BrokenBarrierError

    def capture_temp_file(*args, **kwargs):
        handle = original_named_temp_file(*args, **kwargs)
        observed["raw_path"] = Path(handle.name)
        return handle

    def unexpected_run(*args, **kwargs):
        raise AssertionError("child must not launch after barrier failure")

    monkeypatch.setattr(_MODULE.tempfile, "NamedTemporaryFile", capture_temp_file)
    monkeypatch.setattr(_MODULE.subprocess, "run", unexpected_run)

    result = _MODULE.run_one(
        "python", "barrier-case", b'{"x":1}', repeat=0,
        start_barrier=BrokenBarrier(),
    )

    assert result["accepted"] is False
    assert result["measurement_outcome"] == "start-barrier-failure"
    assert result["error_tail"] == "concurrency start barrier broken"
    assert "raw_path" in observed
    assert not observed["raw_path"].exists()



def test_concurrent_cpu_aggregation_preserves_children_and_marks_missing():
    results = [
        {
            "repeat": 10,
            "accepted": True,
            "cpu_user_microseconds": 100,
            "cpu_system_microseconds": 20,
        },
        {
            "repeat": 11,
            "accepted": True,
            "cpu_user_microseconds": 25,
            "cpu_system_microseconds": 5,
        },
        {"repeat": 12, "accepted": False, "error_tail": "timeout"},
        {
            "repeat": 13,
            "accepted": True,
            "cpu_user_microseconds": True,
            "cpu_system_microseconds": 7,
        },
    ]

    telemetry = _MODULE._aggregate_child_cpu(results)

    assert telemetry["process_cpu"] == [
        {
            "repeat": 10,
            "accepted": True,
            "cpu_user_microseconds": 100,
            "cpu_system_microseconds": 20,
        },
        {
            "repeat": 11,
            "accepted": True,
            "cpu_user_microseconds": 25,
            "cpu_system_microseconds": 5,
        },
    ]
    assert telemetry["cpu_measurement_count"] == 2
    assert telemetry["cpu_measurement_missing_count"] == 2
    assert telemetry["cpu_user_microseconds_total"] == 125
    assert telemetry["cpu_system_microseconds_total"] == 25


class _ImmediateFuture:
    def __init__(self, value):
        self._value = value

    def result(self):
        return self._value


class _ImmediateExecutor:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def __init__(self, *args, **kwargs):
        pass

    def submit(self, function, *args, **kwargs):
        return _ImmediateFuture(function(*args, **kwargs))


class _NoWaitBarrier:
    def __init__(self, parties):
        self.parties = parties

    def wait(self, timeout=None):
        return 0


def test_run_concurrency_wires_child_cpu_telemetry_into_result(monkeypatch):
    children = [
        {
            "repeat": 20,
            "accepted": True,
            "cpu_user_microseconds": 100,
            "cpu_system_microseconds": 20,
        },
        {
            "repeat": 21,
            "accepted": False,
            "cpu_user_microseconds": 25,
            "cpu_system_microseconds": 5,
        },
        {"repeat": 22, "accepted": False, "error_tail": "timeout"},
        {
            "repeat": 23,
            "accepted": "true",
            "cpu_user_microseconds": 999,
            "cpu_system_microseconds": 999,
        },
    ]

    monkeypatch.setattr(_MODULE, "cgroup_peak_file", lambda: (None, "unavailable"))
    monkeypatch.setattr(_MODULE.concurrent.futures, "ThreadPoolExecutor", _ImmediateExecutor)
    monkeypatch.setattr(_MODULE.threading, "Barrier", _NoWaitBarrier)
    monkeypatch.setattr(_MODULE, "run_one", lambda *args, **kwargs: children.pop(0))

    result = _MODULE.run_concurrency("python", b'{"x":1}', workers=4, repeat=5)

    assert result["completed"] == 4
    assert result["accepted"] == 1
    assert result["process_cpu"] == [
        {
            "repeat": 20,
            "accepted": True,
            "cpu_user_microseconds": 100,
            "cpu_system_microseconds": 20,
        },
        {
            "repeat": 21,
            "accepted": False,
            "cpu_user_microseconds": 25,
            "cpu_system_microseconds": 5,
        },
    ]
    assert result["cpu_measurement_count"] == 2
    assert result["cpu_measurement_missing_count"] == 2
    assert result["cpu_user_microseconds_total"] == 125
    assert result["cpu_system_microseconds_total"] == 25


def test_concurrent_cpu_aggregation_explains_missing_measurement_outcomes():
    results = [
        {"repeat": 40, "accepted": True},
        {"repeat": 41, "accepted": False, "error_tail": "timeout"},
        {"repeat": 42, "accepted": "true"},
        {
            "repeat": 43,
            "accepted": True,
            "cpu_user_microseconds": 10,
            "cpu_system_microseconds": 2,
        },
        {
            "repeat": 44,
            "accepted": False,
            "cpu_user_microseconds": 3,
            "cpu_system_microseconds": 1,
        },
        {
            "repeat": 45,
            "accepted": None,
            "cpu_user_microseconds": 8,
            "cpu_system_microseconds": 1,
        },
    ]

    telemetry = _MODULE._aggregate_child_cpu(results)

    assert telemetry["cpu_measurement_count"] == 2
    assert telemetry["cpu_measurement_missing_count"] == 4
    assert telemetry["cpu_measurement_missing_by_acceptance"] == {
        "accepted_true": 1,
        "accepted_false": 1,
        "acceptance_invalid": 2,
    }
    assert (
        sum(telemetry["cpu_measurement_missing_by_acceptance"].values())
        == telemetry["cpu_measurement_missing_count"]
    )
    assert telemetry["cpu_user_microseconds_total"] == 13
    assert telemetry["cpu_system_microseconds_total"] == 3


def test_run_one_classifies_invalid_child_output_and_process_launch_error(monkeypatch):
    def invalid_output(command, **kwargs):
        return SimpleNamespace(returncode=0, stdout="not-json\\n", stderr="")

    monkeypatch.setattr(_MODULE.subprocess, "run", invalid_output)
    invalid = _MODULE.run_one("python", "invalid-output", b'{"x":1}', repeat=0)
    assert invalid["measurement_outcome"] == "child-output-invalid"
    assert invalid["accepted"] is False

    def launch_error(command, **kwargs):
        raise OSError("synthetic executable missing")

    monkeypatch.setattr(_MODULE.subprocess, "run", launch_error)
    failed = _MODULE.run_one("python", "launch-error", b'{"x":1}', repeat=1)
    assert failed["measurement_outcome"] == "process-launch-error"
    assert "synthetic executable missing" in failed["error_tail"]

    def decode_error(command, **kwargs):
        raise UnicodeDecodeError("utf-8", b"\\xff", 0, 1, "invalid byte")

    monkeypatch.setattr(_MODULE.subprocess, "run", decode_error)
    undecodable = _MODULE.run_one("python", "decode-error", b'{"x":1}', repeat=2)
    assert undecodable["measurement_outcome"] == "child-output-decode-error"


def test_concurrent_cpu_aggregation_classifies_missing_by_execution_stage():
    results = [
        {"accepted": True, "measurement_outcome": "child-completed"},
        {"accepted": False, "measurement_outcome": "child-exit-nonzero"},
        {"accepted": False, "measurement_outcome": "subprocess-timeout"},
        {"accepted": False, "measurement_outcome": "start-barrier-failure"},
        {"accepted": False, "measurement_outcome": "child-output-invalid"},
        {"accepted": False, "measurement_outcome": "process-launch-error"},
        {"accepted": False, "measurement_outcome": "future-unrecognized-value"},
        {"accepted": False, "measurement_outcome": ["not", "hashable"]},
        {
            "accepted": True,
            "measurement_outcome": "child-completed",
            "cpu_user_microseconds": 7,
            "cpu_system_microseconds": 3,
        },
    ]

    telemetry = _MODULE._aggregate_child_cpu(results)
    by_stage = telemetry["cpu_measurement_missing_by_execution_outcome"]

    assert by_stage == {
        "child-completed": 1,
        "child-exit-nonzero": 1,
        "subprocess-timeout": 1,
        "start-barrier-failure": 1,
        "child-output-invalid": 1,
        "child-output-decode-error": 0,
        "process-launch-error": 1,
        "outcome-unclassified": 2,
    }
    assert sum(by_stage.values()) == telemetry["cpu_measurement_missing_count"] == 8
