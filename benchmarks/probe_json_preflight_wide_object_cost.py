"""Compare Python/Node duplicate-member preflight cost on wide JSON objects."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import statistics
import subprocess
import time
import tracemalloc
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
NODE = ROOT / "scripts" / "probe_json_preflight_wide_object_cost.mjs"
MAX_BYTES = 1_048_576


def reject_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object member")
        result[key] = value
    return result


def parse_python(raw: str) -> Any:
    if len(raw.encode("utf-8", errors="strict")) > MAX_BYTES:
        raise ValueError("input limit")
    return json.loads(
        raw,
        object_pairs_hook=reject_pairs,
        parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)),
    )


def build_raw(size: int, mode: str) -> str:
    if type(size) is not int or not 1 <= size <= 40_000:
        raise ValueError("size must be an integer in [1, 40000]")
    if mode not in {"unique", "duplicate-first", "duplicate-last"}:
        raise ValueError("unsupported mode")

    pairs = [(f"k{number}", number) for number in range(size)]
    if mode == "duplicate-first":
        pairs.insert(1, ("k0", -1))
    elif mode == "duplicate-last":
        pairs.append(("k0", -1))

    raw = "{" + ",".join(
        json.dumps(key) + ":" + str(value) for key, value in pairs
    ) + "}"
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise ValueError("generated input exceeds the 1 MiB prototype ceiling")
    return raw


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


def measure_python(raw: str, repeats: int) -> dict[str, float | int]:
    durations: list[float] = []
    peaks: list[int] = []
    expected = '"k0":-1' not in raw

    for _ in range(repeats):
        tracemalloc.start()
        started = time.perf_counter()
        try:
            parse_python(raw)
            accepted = True
        except ValueError:
            accepted = False
        durations.append((time.perf_counter() - started) * 1000)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        if accepted is not expected:
            raise AssertionError("Python parser returned an unexpected acceptance result")
        peaks.append(peak)

    return {
        "p50_ms": round(statistics.median(durations), 4),
        "p95_ms": round(p95(durations), 4),
        "peak_tracemalloc_bytes": int(statistics.median(peaks)),
    }


def measure_node(raw: str, repeats: int) -> dict[str, float | int]:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js is required for this cross-runtime benchmark")

    wall_times: list[float] = []
    scanner_times: list[float] = []
    rss_values: list[int] = []
    heap_values: list[int] = []
    expected = '"k0":-1' not in raw

    for _ in range(repeats):
        started = time.perf_counter()
        completed = subprocess.run(
            [node, str(NODE)],
            input=raw,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=30,
        )
        wall_times.append((time.perf_counter() - started) * 1000)
        result = json.loads(completed.stdout)

        if result["accepted"] is not expected:
            raise AssertionError("Node parser returned an unexpected acceptance result")
        scanner_times.append(float(result["elapsed_ms"]))
        rss_values.append(int(result["rss_bytes"]))
        heap_values.append(int(result["heap_used_bytes"]))

    return {
        "process_p50_ms": round(statistics.median(wall_times), 4),
        "process_p95_ms": round(p95(wall_times), 4),
        "scanner_p50_ms": round(statistics.median(scanner_times), 4),
        "rss_bytes": int(statistics.median(rss_values)),
        "heap_used_bytes": int(statistics.median(heap_values)),
    }


def run_benchmark(sizes: list[int], repeats: int = 3) -> dict[str, Any]:
    if type(repeats) is not int or not 1 <= repeats <= 9:
        raise ValueError("repeats must be an integer in [1, 9]")

    rows = []
    for size in sizes:
        for mode in ("unique", "duplicate-first", "duplicate-last"):
            raw = build_raw(size, mode)
            rows.append(
                {
                    "members": size,
                    "mode": mode,
                    "input_bytes": len(raw.encode("utf-8")),
                    "repeats": repeats,
                    "python": measure_python(raw, repeats),
                    "node": measure_node(raw, repeats),
                }
            )

    return {
        "benchmark": "wide-object duplicate-member preflight",
        "max_input_bytes": MAX_BYTES,
        "rows": rows,
        "limitations": [
            "flat synthetic objects only",
            "Node RSS includes runtime startup, not incremental peak allocation",
            "Node heap-used is a post-parse snapshot, not peak heap allocation",
            "Python tracemalloc excludes native/interpreter allocations",
            "Node wall time includes process startup; Python timing is in-process",
            "no transport, concurrency, database, or endpoint workload is modeled",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 1_000, 10_000, 25_000])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()

    if any(size < 1 or size > 40_000 for size in args.sizes):
        parser.error("--sizes values must be in [1, 40000]")
    print(json.dumps(run_benchmark(args.sizes, args.repeats), sort_keys=True))


if __name__ == "__main__":
    main()
