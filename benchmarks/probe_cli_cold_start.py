#!/usr/bin/env python3
"""Measure HUMANITY OS CLI process startup without touching user data.

The probe launches fresh interpreters for each sample. It intentionally invokes
only --help and --generate-api-token: neither operation should open a workspace
database or start the HTTP server. Token output is validated but never emitted.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def run_case(root: Path, arguments: list[str], repeats: int) -> dict[str, object]:
    environment = os.environ.copy()
    source = str(root / "src")
    existing = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = source if not existing else source + os.pathsep + existing
    command = [sys.executable, "-m", "humanity_os.cli", *arguments]

    # One unreported warm-up catches setup/import errors before collecting samples.
    warmup = subprocess.run(command, env=environment, capture_output=True, text=True, check=False)
    if warmup.returncode != 0:
        raise RuntimeError(
            f"warm-up failed for {arguments!r}: exit={warmup.returncode}; "
            f"stderr={warmup.stderr[-1000:]}"
        )

    samples_ms: list[float] = []
    output_bytes = 0
    for _ in range(repeats):
        started = time.perf_counter_ns()
        result = subprocess.run(
            command, env=environment, capture_output=True, text=True, check=False
        )
        elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
        if result.returncode != 0:
            raise RuntimeError(
                f"command failed for {arguments!r}: exit={result.returncode}; "
                f"stderr={result.stderr[-1000:]}"
            )
        if arguments == ["--generate-api-token"]:
            token = result.stdout.strip()
            if len(token) < 40:
                raise RuntimeError("token-generation output did not meet expected length")
        elif arguments == ["--help"] and "usage:" not in result.stdout.lower():
            raise RuntimeError("help output did not contain argparse usage")
        samples_ms.append(elapsed_ms)
        output_bytes = len(result.stdout.encode("utf-8"))

    return {
        "arguments": arguments,
        "repeats": repeats,
        "median_ms": round(statistics.median(samples_ms), 3),
        "p95_ms_nearest_rank": round(percentile(samples_ms, 0.95), 3),
        "min_ms": round(min(samples_ms), 3),
        "max_ms": round(max(samples_ms), 3),
        "stdout_bytes": output_bytes,
        "exit_code": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 100:
        parser.error("--repeats must be between 1 and 100")
    root = args.root.resolve()
    if not (root / "src" / "humanity_os" / "cli.py").is_file():
        parser.error("--root must point to a HUMANITY OS source checkout")

    report = {
        "probe": "humanity-os-cli-cold-start",
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "implementation": platform.python_implementation(),
        "measurement": "fresh subprocess wall-clock; includes interpreter startup",
        "cases": [
            run_case(root, ["--help"], args.repeats),
            run_case(root, ["--generate-api-token"], args.repeats),
        ],
        "limitations": [
            "single host and interpreter only",
            "process startup includes OS scheduling and filesystem cache effects",
            "not an HTTP server startup or end-to-end latency benchmark",
            "no user database is opened and generated token values are not recorded",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
