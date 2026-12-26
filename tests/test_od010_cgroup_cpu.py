"""Deterministic parser tests for the OD-010 cgroup CPU research probe."""

import importlib.util
from pathlib import Path

_MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_od010_cgroup_cpu.py"
)
_SPEC = importlib.util.spec_from_file_location("probe_od010_cgroup_cpu", _MODULE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)


def test_parse_cpu_stat_preserves_known_counters_and_ignores_future_fields():
    result = _MODULE.parse_cpu_stat(
        "usage_usec 1200\nuser_usec 700\nsystem_usec 500\n"
        "nr_periods 12\nnr_throttled 3\nthrottled_usec 900\n"
        "future_counter 44\n"
    )
    assert result == {
        "usage_usec": 1200,
        "user_usec": 700,
        "system_usec": 500,
        "nr_periods": 12,
        "nr_throttled": 3,
        "throttled_usec": 900,
    }


def test_parse_cpu_stat_rejects_duplicate_keys():
    try:
        _MODULE.parse_cpu_stat("usage_usec 10\nusage_usec 11\n")
    except ValueError as exc:
        assert "duplicate" in str(exc)
    else:
        raise AssertionError("duplicate cpu.stat key was accepted")


def test_parse_cpu_stat_rejects_missing_usage_and_malformed_counters():
    for raw in ("user_usec 10\n", "usage_usec -1\n", "usage_usec 1.5\n",
                "usage_usec true\n", "usage_usec 1 extra\n"):
        try:
            _MODULE.parse_cpu_stat(raw)
        except ValueError:
            continue
        raise AssertionError(f"invalid cpu.stat input was accepted: {raw!r}")


def test_parse_cpu_max_supports_unlimited_and_fractional_cpu_quota():
    assert _MODULE.parse_cpu_max("max 100000\n") == {
        "quota_microseconds": None,
        "period_microseconds": 100000,
        "quota_cpus": None,
        "quota_kind": "unlimited",
    }
    assert _MODULE.parse_cpu_max("150000 100000") == {
        "quota_microseconds": 150000,
        "period_microseconds": 100000,
        "quota_cpus": 1.5,
        "quota_kind": "limited",
    }


def test_parse_cpu_max_rejects_zero_negative_and_malformed_values():
    for raw in ("1000 0", "0 100000", "-1 100000", "max 0",
                "1.5 100000", "max 100000 extra"):
        try:
            _MODULE.parse_cpu_max(raw)
        except ValueError:
            continue
        raise AssertionError(f"invalid cpu.max input was accepted: {raw!r}")


def test_counter_delta_never_reports_negative_work_after_counter_reset():
    result = _MODULE.counter_delta(
        {"usage_usec": 100, "nr_throttled": 5},
        {"usage_usec": 140, "nr_throttled": 2},
    )
    assert result == {
        "deltas": {"usage_usec": 40},
        "counter_decreased": ["nr_throttled"],
        "complete": False,
    }


def test_counter_delta_reports_complete_monotonic_snapshot():
    required = {
        "usage_usec": 100,
        "nr_periods": 10,
        "nr_throttled": 5,
        "throttled_usec": 40,
    }
    after = {
        "usage_usec": 160,
        "nr_periods": 14,
        "nr_throttled": 8,
        "throttled_usec": 75,
    }
    result = _MODULE.counter_delta(required, after)
    assert result == {
        "deltas": {
            "nr_periods": 4,
            "nr_throttled": 3,
            "throttled_usec": 35,
            "usage_usec": 60,
        },
        "counter_decreased": [],
        "complete": True,
    }


def test_counter_delta_is_incomplete_when_throttling_fields_are_missing():
    result = _MODULE.counter_delta(
        {"usage_usec": 100}, {"usage_usec": 140}
    )
    assert result["deltas"] == {"usage_usec": 40}
    assert result["complete"] is False


def test_parse_cpu_stat_local_reads_inherited_throttling_counter():
    assert _MODULE.parse_cpu_stat_local("throttled_usec 321\n") == 321


def test_parse_cpu_stat_local_rejects_missing_duplicate_and_malformed_values():
    for raw in ("", "usage_usec 1\n", "throttled_usec 1\nthrottled_usec 2\n",
                "throttled_usec -1\n", "throttled_usec 1.5\n"):
        try:
            _MODULE.parse_cpu_stat_local(raw)
        except ValueError:
            continue
        raise AssertionError(f"invalid cpu.stat.local input was accepted: {raw!r}")
