"""Bounded OD-010 cgroup-v2 CPU accounting/throttling experiment.

Run inside a dedicated disposable cgroup-v2 leaf:
    python benchmarks/probe_od010_cgroup_cpu.py --workers 4 --duration-seconds 3

This is research-only. It never resets cgroup counters and never selects a
production CPU quota or capacity limit.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
TELEMETRY_MODULE = ROOT / "probe_od010_resource_telemetry.py"
MAX_WORKERS = 16
MAX_DURATION_SECONDS = 30
_COUNTER_KEYS = {
    "usage_usec",
    "user_usec",
    "system_usec",
    "nr_periods",
    "nr_throttled",
    "throttled_usec",
    "nr_bursts",
    "burst_usec",
}
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_THROTTLING_KEYS = {"usage_usec", "nr_periods", "nr_throttled", "throttled_usec"}


def parse_cpu_stat(text: str) -> dict[str, int]:
    """Parse cgroup-v2 cpu.stat without coercion or duplicate-key ambiguity."""
    values: dict[str, int] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        fields = line.split()
        if len(fields) != 2 or not _KEY_RE.fullmatch(fields[0]):
            raise ValueError(f"invalid cpu.stat line {line_number}")
        key, raw_value = fields
        if key in values:
            raise ValueError(f"duplicate cpu.stat key: {key}")
        if not raw_value.isascii() or not raw_value.isdecimal():
            raise ValueError(f"invalid cpu.stat counter for {key}")
        value = int(raw_value)
        if value < 0:
            raise ValueError(f"negative cpu.stat counter for {key}")
        values[key] = value
    if "usage_usec" not in values:
        raise ValueError("cpu.stat is missing required usage_usec")
    return {key: value for key, value in values.items() if key in _COUNTER_KEYS}


def parse_cpu_stat_local(text: str) -> int:
    """Parse the optional cpu.stat.local throttled_usec counter."""
    values: dict[str, int] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        fields = line.split()
        if len(fields) != 2 or fields[0] != "throttled_usec":
            raise ValueError(f"invalid cpu.stat.local line {line_number}")
        if fields[0] in values:
            raise ValueError("duplicate cpu.stat.local throttled_usec")
        raw_value = fields[1]
        if not raw_value.isascii() or not raw_value.isdecimal():
            raise ValueError("invalid cpu.stat.local throttled_usec")
        values[fields[0]] = int(raw_value)
    if "throttled_usec" not in values:
        raise ValueError("cpu.stat.local is missing throttled_usec")
    return values["throttled_usec"]


def parse_cpu_max(text: str) -> dict[str, Any]:
    """Parse cpu.max; 'max' means no quota, period is always positive."""
    fields = text.split()
    if len(fields) != 2:
        raise ValueError("cpu.max must contain exactly quota and period")
    quota_text, period_text = fields
    if not period_text.isascii() or not period_text.isdecimal():
        raise ValueError("cpu.max period must be a positive integer")
    period = int(period_text)
    if period <= 0:
        raise ValueError("cpu.max period must be positive")
    if quota_text == "max":
        return {"quota_microseconds": None, "period_microseconds": period,
                "quota_cpus": None, "quota_kind": "unlimited"}
    if not quota_text.isascii() or not quota_text.isdecimal():
        raise ValueError("cpu.max quota must be 'max' or a positive integer")
    quota = int(quota_text)
    if quota <= 0:
        raise ValueError("cpu.max quota must be positive")
    return {"quota_microseconds": quota, "period_microseconds": period,
            "quota_cpus": quota / period, "quota_kind": "limited"}



_PSI_AVG_RE = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")


def parse_cpu_pressure(text: str) -> dict[str, dict[str, int | float]]:
    """Parse cgroup-v2 cpu.pressure; retain snapshots, not rolling-average deltas."""
    result: dict[str, dict[str, int | float]] = {}
    expected = {"avg10", "avg60", "avg300", "total"}
    for line_number, line in enumerate(text.splitlines(), start=1):
        fields = line.split()
        if len(fields) != 5 or fields[0] not in {"some", "full"}:
            raise ValueError(f"invalid cpu.pressure line {line_number}")
        kind = fields[0]
        if kind in result:
            raise ValueError(f"duplicate cpu.pressure line: {kind}")
        values: dict[str, int | float] = {}
        for field in fields[1:]:
            if "=" not in field:
                raise ValueError(f"invalid cpu.pressure field on line {line_number}")
            key, raw_value = field.split("=", 1)
            if key not in expected or key in values:
                raise ValueError(f"unknown or duplicate cpu.pressure field: {key}")
            if key == "total":
                if not raw_value.isascii() or not raw_value.isdecimal():
                    raise ValueError("invalid cpu.pressure total")
                values[key] = int(raw_value)
            else:
                if not _PSI_AVG_RE.fullmatch(raw_value):
                    raise ValueError(f"invalid cpu.pressure {key}")
                value = float(raw_value)
                if not math.isfinite(value) or not 0 <= value <= 100:
                    raise ValueError(f"cpu.pressure {key} must be between 0 and 100")
                values[key] = value
        if set(values) != expected:
            raise ValueError(f"cpu.pressure line {line_number} is incomplete")
        result[kind] = values
    if "some" not in result:
        raise ValueError("cpu.pressure is missing required some line")
    return result


def cpu_pressure_delta(
    before: dict[str, dict[str, int | float]] | None,
    after: dict[str, dict[str, int | float]] | None,
) -> dict[str, Any]:
    """Classify optional PSI availability and monotonic cumulative totals."""
    if before is None and after is None:
        return {
            "available": False,
            "stable": True,
            "reason": "cpu.pressure unavailable at both snapshots",
        }
    if before is None or after is None:
        return {
            "available": False,
            "stable": False,
            "availability_changed": True,
            "reason": "cpu.pressure availability changed during experiment",
        }
    if before.keys() != after.keys():
        return {
            "available": True,
            "stable": False,
            "line_set_changed": True,
            "reason": "cpu.pressure line availability changed during experiment",
        }
    deltas: dict[str, int] = {}
    decreased: list[str] = []
    for kind in sorted(before):
        previous = before[kind]["total"]
        current = after[kind]["total"]
        if not isinstance(previous, int) or not isinstance(current, int):
            return {
                "available": True,
                "stable": False,
                "reason": "cpu.pressure total is not an integer",
            }
        if current < previous:
            decreased.append(kind)
        else:
            deltas[kind] = current - previous
    return {
        "available": True,
        "stable": not decreased,
        "counter_decreased": decreased,
        "total_usec_delta": deltas,
        "scope": "per-cgroup CPU runqueue pressure; not CPU bandwidth throttling",
    }

def counter_delta(before: dict[str, int], after: dict[str, int]) -> dict[str, Any]:
    """Return monotonic deltas; report resets/decreases instead of negative work."""
    deltas: dict[str, int] = {}
    decreased: list[str] = []
    for key in sorted(before.keys() & after.keys()):
        if after[key] < before[key]:
            decreased.append(key)
        else:
            deltas[key] = after[key] - before[key]
    return {"deltas": deltas, "counter_decreased": decreased,
            "complete": not decreased and _THROTTLING_KEYS.issubset(deltas)}


def local_counter_delta(before: int | None, after: int | None) -> dict[str, Any]:
    """Classify optional cpu.stat.local availability and monotonic delta."""
    if before is None and after is None:
        return {
            "available": False,
            "stable": True,
            "reason": "cpu.stat.local unavailable at both snapshots",
        }
    if before is None or after is None:
        return {
            "available": False,
            "stable": False,
            "availability_changed": True,
            "reason": "cpu.stat.local availability changed during experiment",
        }
    if after < before:
        return {
            "available": True,
            "stable": False,
            "counter_decreased": True,
            "reason": "counter reset or cgroup recreation",
        }
    return {
        "available": True,
        "stable": True,
        "counter_decreased": False,
        "throttled_usec": after - before,
        "scope": "includes throttling inherited from ancestor bandwidth limits",
    }


def quota_snapshot_stable(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """A quota delta is interpretable only when cpu.max is unchanged."""
    return before == after


def _current_leaf() -> tuple[Path | None, str]:
    if not TELEMETRY_MODULE.is_file():
        return None, "od010-telemetry-resolver-unavailable"
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "od010_resource_telemetry_for_cpu_probe", TELEMETRY_MODULE
    )
    if spec is None or spec.loader is None:
        return None, "od010-telemetry-resolver-load-failed"
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        return module._current_cgroup_v2_leaf()
    except (OSError, RuntimeError, ValueError, AttributeError) as exc:
        return None, f"od010-telemetry-resolver-error:{type(exc).__name__}"


def _read_snapshot(
    leaf: Path,
) -> tuple[dict[str, int], dict[str, Any], int | None, dict[str, dict[str, int | float]] | None]:
    stat = parse_cpu_stat((leaf / "cpu.stat").read_text(encoding="ascii"))
    if not _THROTTLING_KEYS.issubset(stat):
        raise ValueError("cpu.stat does not expose the required throttling counters")
    max_path = leaf / "cpu.max"
    if not max_path.is_file():
        raise ValueError("cpu.max is unavailable; CPU controller may not be enabled")
    cpu_max = parse_cpu_max(max_path.read_text(encoding="ascii"))
    local_path = leaf / "cpu.stat.local"
    local_throttled_usec = (
        parse_cpu_stat_local(local_path.read_text(encoding="ascii"))
        if local_path.is_file()
        else None
    )
    pressure_path = leaf / "cpu.pressure"
    cpu_pressure = (
        parse_cpu_pressure(pressure_path.read_text(encoding="ascii"))
        if pressure_path.is_file()
        else None
    )
    return stat, cpu_max, local_throttled_usec, cpu_pressure


def _worker(duration_seconds: float) -> int:
    deadline = time.monotonic() + duration_seconds
    value = 0x12345678
    while time.monotonic() < deadline:
        value = ((value * 1103515245) + 12345) & 0x7FFFFFFF
    return value & 0


def _run_workers(workers: int, duration_seconds: float) -> dict[str, Any]:
    command = [sys.executable, str(Path(__file__).resolve()),
               "--worker", "--duration-seconds", str(duration_seconds)]
    children: list[subprocess.Popen[str]] = []
    try:
        for _ in range(workers):
            children.append(subprocess.Popen(
                command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ))
        outputs = []
        for child in children:
            stdout, stderr = child.communicate(timeout=duration_seconds + 15)
            outputs.append({"returncode": child.returncode,
                            "stdout": stdout[-200:], "stderr": stderr[-500:]})
        return {"workers_completed": sum(x["returncode"] == 0 for x in outputs),
                "workers_requested": workers, "worker_results": outputs}
    except (OSError, subprocess.TimeoutExpired) as exc:
        for child in children:
            if child.poll() is None:
                child.kill()
        for child in children:
            try:
                child.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
        return {"workers_completed": 0, "workers_requested": workers,
                "worker_error": type(exc).__name__}
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate()


def run_experiment(workers: int, duration_seconds: float) -> dict[str, Any]:
    leaf, resolution = _current_leaf()
    if leaf is None:
        return {"status": "skipped", "reason": resolution,
                "attribution": "unavailable"}
    try:
        before, cpu_max, local_before, pressure_before = _read_snapshot(leaf)
    except (OSError, UnicodeError, ValueError) as exc:
        return {
            "status": "skipped",
            "reason": f"cpu-cgroup-preflight:{type(exc).__name__}",
            "attribution": "unavailable",
        }
    started = time.monotonic()
    worker_result = _run_workers(workers, duration_seconds)
    elapsed = time.monotonic() - started
    try:
        after, cpu_max_after, local_after, pressure_after = _read_snapshot(leaf)
        delta = counter_delta(before, after)
        local_delta = local_counter_delta(local_before, local_after)
        pressure_delta = cpu_pressure_delta(pressure_before, pressure_after)
        cpu_max_stable = quota_snapshot_stable(cpu_max, cpu_max_after)
    except (OSError, UnicodeError, ValueError) as exc:
        return {
            "status": "incomplete",
            "reason": f"cpu-cgroup-postflight:{type(exc).__name__}",
            "worker_result": worker_result,
            "elapsed_seconds": round(elapsed, 6),
            "attribution": (
                "current-process-cgroup-leaf; exclusivity-not-verifiable"
            ),
        }
    return {
        "status": "completed" if delta["complete"] and local_delta["stable"]
        and pressure_delta["stable"] and cpu_max_stable and worker_result.get("workers_completed") == workers
        else "incomplete",
        "cgroup_resolution": resolution,
        "cgroup_leaf": str(leaf),
        "attribution": "current-process-cgroup-leaf; exclusivity-not-verifiable",
        "cpu_max": cpu_max,
        "cpu_max_after": cpu_max_after,
        "cpu_max_stable": cpu_max_stable,
        "workers": workers,
        "requested_duration_seconds": duration_seconds,
        "elapsed_seconds": round(elapsed, 6),
        "before": before,
        "after": after,
        "delta": delta,
        "local_throttling": local_delta,
        "cpu_pressure_before": pressure_before,
        "cpu_pressure_after": pressure_after,
        "cpu_pressure_delta": pressure_delta,
        "worker_result": worker_result,
        "interpretation": {
            "usage_usec": (
                "cgroup aggregate CPU time; includes any other tasks in this leaf"
            ),
            "nr_throttled": "periods in which the cgroup was throttled",
            "throttled_usec": (
                "non-hierarchical: only this cgroup's own bandwidth limit"
            ),
            "cpu.stat.local.throttled_usec": (
                "local runqueue throttling; may include ancestor bandwidth limits"
            ),
            "cpu.pressure.some": (
                "per-cgroup CPU runqueue pressure; separate from bandwidth throttling"
            ),
            "quota_cpus": (
                "configured quota divided by period, not observed CPU utilization"
            ),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--duration-seconds", type=float, default=2)
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    if (not math.isfinite(args.duration_seconds) or args.duration_seconds <= 0
            or args.duration_seconds > MAX_DURATION_SECONDS):
        parser.error(f"--duration-seconds must be > 0 and <= {MAX_DURATION_SECONDS}")
    if args.worker:
        return _worker(args.duration_seconds)
    if args.workers < 1 or args.workers > MAX_WORKERS:
        parser.error(f"--workers must be between 1 and {MAX_WORKERS}")
    print(json.dumps(run_experiment(args.workers, args.duration_seconds),
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
