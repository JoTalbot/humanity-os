"""Validate and summarize OD-010 raw-input telemetry JSONL.

Research-only: this summarizes recorded observations. It does not infer
production limits or combine per-process RSS high-water marks.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

RUNTIMES = ("python", "javascript")
CASES = tuple(
    [f"depth-{value}" for value in (63, 64, 65, 256, 1024)]
    + [f"string-{value}" for value in (65536, 262144, 1048576, 4194304)]
    + [f"raw-document-{value}" for value in (262143, 262144, 262145)]
    + [
        f"{shape}-{count}"
        for count in (1000, 10000, 50000)
        for shape in ("wide-array", "wide-object")
    ]
)
WORKERS = (1, 4, 16)
REPEATS = 5
VERIFIED_PREFLIGHT = "verified-configured-path-matches-current-process-cgroup-v2-leaf"


def _number(value: Any) -> bool:
    """Accept only finite, non-negative measurements (not bools)."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


_MEASUREMENT_KEYS = {
    "elapsed_ms",
    "peak_rss_bytes",
    "cpu_user_microseconds",
    "cpu_system_microseconds",
    "median_ms",
}


def _negative_measurement(value: Any, key: str | None = None) -> bool:
    if isinstance(value, dict):
        return any(_negative_measurement(child, child_key) for child_key, child in value.items())
    if isinstance(value, list):
        return any(_negative_measurement(child, key) for child in value)
    return (
        key in _MEASUREMENT_KEYS
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value < 0
    )


def _byte_count(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    return None


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return round(ordered[index], 3)


def _stats(values: Iterable[Any]) -> dict[str, float | int | None]:
    numbers = [float(value) for value in values if _number(value)]
    return {
        "count": len(numbers),
        "median": round(statistics.median(numbers), 3) if numbers else None,
        "p95_nearest_rank": _percentile(numbers, 0.95),
    }


def _read_jsonl(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {line_number}: invalid JSON: {exc.msg}") from exc
        if not isinstance(row, dict):
            raise TypeError(f"line {line_number}: expected a JSON object")
        rows.append(row)
    return rows


def _valid_attributable_sample(item: dict[str, Any]) -> bool:
    peak_before = _byte_count(item.get("cgroup_memory_peak_before_bytes"))
    current_before = _byte_count(item.get("cgroup_memory_current_before_bytes"))
    reset_value = _byte_count(item.get("cgroup_peak_reset_value_bytes"))
    peak_after = _byte_count(item.get("cgroup_memory_peak_bytes"))
    current_after = _byte_count(item.get("cgroup_memory_current_after_bytes"))
    return (
        item.get("cgroup_peak_reset_succeeded") is True
        and item.get("cgroup_peak_scope") == "dedicated-cgroup-experiment"
        and item.get("cgroup_attribution_preflight") == VERIFIED_PREFLIGHT
        and all(
            value is not None
            for value in (peak_before, current_before, reset_value, peak_after, current_after)
        )
        and peak_before >= current_before
        and reset_value <= current_before
        and reset_value < peak_before
        and peak_after >= reset_value
        and peak_after >= current_after
    )


def summarize(text: str) -> dict[str, Any]:
    rows = _read_jsonl(text)
    environment_rows = [row for row in rows if "environment" in row]
    if len(environment_rows) > 1:
        raise ValueError("JSONL must contain at most one environment record")
    if environment_rows and not isinstance(environment_rows[0]["environment"], dict):
        raise ValueError("environment record must contain a JSON object")
    environment = environment_rows[0]["environment"] if environment_rows else None

    startup: dict[str, dict[str, Any]] = {}
    isolated: dict[tuple[str, str], dict[int, dict[str, Any]]] = defaultdict(dict)
    concurrency: dict[tuple[str, int], dict[int, dict[str, Any]]] = defaultdict(dict)
    unclassified = 0
    invalid_metric_records = sum(_negative_measurement(row) for row in rows)

    for row in rows:
        if "environment" in row:
            continue
        if isinstance(row.get("startup_baseline"), dict):
            item = row["startup_baseline"]
            runtime = item.get("runtime")
            if runtime not in RUNTIMES or runtime in startup:
                raise ValueError(f"invalid or duplicate startup baseline runtime: {runtime!r}")
            startup[runtime] = item
            continue
        if isinstance(row.get("concurrency"), dict):
            item = row["concurrency"]
            runtime, workers, repeat = item.get("runtime"), item.get("workers"), item.get("repeat")
            if (
                runtime not in RUNTIMES
                or workers not in WORKERS
                or isinstance(workers, bool)
                or not isinstance(repeat, int)
                or isinstance(repeat, bool)
                or repeat not in range(REPEATS)
            ):
                raise ValueError("invalid concurrency record identity")
            key = (runtime, workers)
            if repeat in concurrency[key]:
                raise ValueError(f"duplicate concurrency record: {key}, repeat {repeat}")
            concurrency[key][repeat] = item
            continue
        runtime, case, repeat = row.get("runtime"), row.get("case"), row.get("repeat")
        if (
            runtime in RUNTIMES
            and case in CASES
            and isinstance(repeat, int)
            and not isinstance(repeat, bool)
            and repeat in range(REPEATS)
        ):
            key = (runtime, case)
            if repeat in isolated[key]:
                raise ValueError(f"duplicate isolated record: {key}, repeat {repeat}")
            isolated[key][repeat] = row
        else:
            unclassified += 1

    isolated_summary: list[dict[str, Any]] = []
    for runtime in RUNTIMES:
        for case in CASES:
            samples = isolated.get((runtime, case), {})
            ordered = [samples[index] for index in sorted(samples)]
            successful = [item for item in ordered if item.get("accepted") is True]
            isolated_summary.append({
                "runtime": runtime,
                "case": case,
                "samples": len(ordered),
                "expected_samples": REPEATS,
                "complete": len(ordered) == REPEATS and set(samples) == set(range(REPEATS)),
                "accepted": sum(item.get("accepted") is True for item in ordered),
                "rejected_or_failed": sum(item.get("accepted") is not True for item in ordered),
                "elapsed_ms": _stats(item.get("elapsed_ms") for item in ordered),
                "peak_rss_bytes": _stats(item.get("peak_rss_bytes") for item in successful),
                "cpu_user_microseconds": _stats(
                    item.get("cpu_user_microseconds") for item in successful
                ),
                "cpu_system_microseconds": _stats(
                    item.get("cpu_system_microseconds") for item in successful
                ),
            })

    concurrency_summary: list[dict[str, Any]] = []
    for runtime in RUNTIMES:
        for workers in WORKERS:
            samples = concurrency.get((runtime, workers), {})
            ordered = [samples[index] for index in sorted(samples)]
            attributable = [item for item in ordered if _valid_attributable_sample(item)]
            process_rss = [
                value["peak_rss_bytes"]
                for item in ordered
                for value in (
                    item.get("process_peak_rss")
                    if isinstance(item.get("process_peak_rss"), list)
                    else []
                )
                if isinstance(value, dict) and _number(value.get("peak_rss_bytes"))
            ]
            concurrency_summary.append({
                "runtime": runtime,
                "workers": workers,
                "samples": len(ordered),
                "expected_samples": REPEATS,
                "complete": len(ordered) == REPEATS and set(samples) == set(range(REPEATS)),
                "accepted_workers": sum(int(item.get("accepted", 0)) for item in ordered),
                "completed_workers": sum(int(item.get("completed", 0)) for item in ordered),
                "elapsed_ms": _stats(item.get("elapsed_ms") for item in ordered),
                "per_child_peak_rss_bytes": _stats(process_rss),
                "aggregate_cgroup_peak_bytes": {
                    **_stats(item.get("cgroup_memory_peak_bytes") for item in attributable),
                    "attributable_samples": len(attributable),
                    "expected_samples": REPEATS,
                    "complete": len(attributable) == REPEATS,
                },
            })

    startup_complete = set(startup) == set(RUNTIMES) and all(
        isinstance(startup[runtime].get("samples_ms"), list)
        and len(startup[runtime]["samples_ms"]) == REPEATS
        and all(_number(value) for value in startup[runtime]["samples_ms"])
        and _number(startup[runtime].get("median_ms"))
        for runtime in RUNTIMES if runtime in startup
    )
    all_complete = (
        environment is not None
        and startup_complete
        and all(item["complete"] for item in isolated_summary)
        and all(item["complete"] for item in concurrency_summary)
        and unclassified == 0
        and invalid_metric_records == 0
    )
    return {
        "schema": "od010-resource-telemetry-summary-v1",
        "research_only": True,
        "dataset_complete": all_complete,
        "environment": environment,
        "startup_baseline": {
            runtime: {
                "samples_ms": startup[runtime].get("samples_ms", []),
                "median_ms": startup[runtime].get("median_ms"),
                "complete": (
                    isinstance(startup[runtime].get("samples_ms"), list)
                    and len(startup[runtime]["samples_ms"]) == REPEATS
                    and all(_number(value) for value in startup[runtime]["samples_ms"])
                    and _number(startup[runtime].get("median_ms"))
                ),
            }
            for runtime in RUNTIMES if runtime in startup
        },
        "isolated_cases": isolated_summary,
        "concurrency": concurrency_summary,
        "unclassified_records": unclassified,
        "invalid_metric_records": invalid_metric_records,
        "interpretation": {
            "rss": "Process-wide child high-water marks; not parser-only allocation.",
            "per_child_rss": "Per-process maxima are summarized separately and never summed.",
            "aggregate_memory": (
                "Included only for samples with verified dedicated-cgroup preflight and reset."
            ),
            "limits": "No production limit or capacity guarantee is inferred.",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", default="-", help="JSONL path, or - for stdin")
    parser.add_argument("--output", help="optional path for the JSON summary")
    args = parser.parse_args()

    source = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
    result = summarize(source)
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
