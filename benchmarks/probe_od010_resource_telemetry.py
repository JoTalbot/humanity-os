"""Repeated raw-input RSS/CPU and concurrency probe for OD-010.

Run from a full checkout:
    python benchmarks/probe_od010_resource_telemetry.py

Research-only. Requires Python, Node.js, and (for aggregate peak memory)
a writable cgroup-v2 memory.peak file. No production limit is inferred.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON_RUNNER = ROOT / "probe_od010_json_conformance.py"
JS_RUNNER = ROOT / "probe_od010_json_conformance.mjs"
REPEATS = 5
WORKERS = (1, 4, 16)


def cases() -> list[tuple[str, bytes]]:
    values: list[tuple[str, bytes]] = []
    for depth in (63, 64, 65, 256, 1024):
        values.append((f"depth-{depth}", (b"[" * depth) + b"0" + (b"]" * depth)))
    for size in (64 * 1024, 256 * 1024, 1024 * 1024, 4 * 1024 * 1024):
        values.append((f"string-{size}", b'{"payload":"' + b"x" * size + b'"}'))
    for size in (256 * 1024 - 1, 256 * 1024, 256 * 1024 + 1):
        values.append((f"raw-document-{size}", b'{"payload":"' + b"x" * (size - 14) + b'"}'))
    for count in (1000, 10000, 50000):
        array = json.dumps(list(range(count)), separators=(",", ":")).encode()
        obj = json.dumps({f"k{i:06d}": i for i in range(count)}, separators=(",", ":"), sort_keys=True).encode()
        values.extend(((f"wide-array-{count}", array), (f"wide-object-{count}", obj)))
    return values


def command_for(runtime: str, raw_path: Path) -> list[str]:
    if runtime == "python":
        return [sys.executable, str(PYTHON_RUNNER), "--raw-input", str(raw_path)]
    return ["node", str(JS_RUNNER), "--raw-input", str(raw_path)]


def run_one(runtime: str, case_id: str, raw: bytes, repeat: int) -> dict[str, object]:
    with tempfile.NamedTemporaryFile(prefix="od010-raw-", suffix=".json", delete=False) as handle:
        handle.write(raw)
        raw_path = Path(handle.name)
    try:
        started = time.perf_counter()
        result = subprocess.run(
            command_for(runtime, raw_path), cwd=ROOT, capture_output=True,
            text=True, timeout=60, check=False,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000
        if result.returncode != 0:
            return {"runtime": runtime, "case": case_id, "repeat": repeat,
                    "accepted": False, "elapsed_ms": round(elapsed_ms, 3),
                    "error_tail": (result.stderr or result.stdout)[-500:]}
        child = json.loads(result.stdout.strip().splitlines()[-1])
        return {"runtime": runtime, "case": case_id, "repeat": repeat,
                "accepted": child["accepted"], "elapsed_ms": round(elapsed_ms, 3),
                **child}
    except subprocess.TimeoutExpired:
        return {"runtime": runtime, "case": case_id, "repeat": repeat,
                "accepted": False, "elapsed_ms": 60000, "error_tail": "timeout"}
    finally:
        raw_path.unlink(missing_ok=True)


def startup_baseline(runtime: str) -> dict[str, object]:
    command = [sys.executable, "-c", "pass"] if runtime == "python" else ["node", "-e", ""]
    samples = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
        samples.append((time.perf_counter() - started) * 1000)
    return {"runtime": runtime, "samples_ms": [round(x, 3) for x in samples],
            "median_ms": round(statistics.median(samples), 3)}


def cgroup_peak_file() -> Path | None:
    # Never reset a host/root cgroup high-water mark implicitly. A caller may
    # opt in to a dedicated, disposable cgroup via this explicit path.
    configured = os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH")
    candidate = Path(configured) if configured else Path("/sys/fs/cgroup/memory.peak")
    return candidate if candidate.is_file() else None


def run_concurrency(runtime: str, raw: bytes, workers: int) -> dict[str, object]:
    peak_file = cgroup_peak_file()
    before_current = None
    peak_reset = False
    peak_before = None
    if peak_file:
        current_file = peak_file.with_name("memory.current")
        if current_file.exists():
            before_current = current_file.read_text().strip()
        try:
            peak_before = int(peak_file.read_text().strip())
        except (OSError, ValueError):
            pass
        # Reset only an explicitly supplied dedicated cgroup, never the
        # ambient/root cgroup used by other workloads.
        if os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH"):
            try:
                peak_file.write_text("0")
                peak_reset = True
            except OSError:
                pass
    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_one, runtime, f"concurrency-{workers}", raw, i)
                   for i in range(workers)]
        results = [future.result() for future in futures]
    elapsed = (time.perf_counter() - started) * 1000
    peak = None
    after_current = None
    if peak_file:
        try:
            peak = int(peak_file.read_text().strip())
            current_file = peak_file.with_name("memory.current")
            if current_file.exists():
                after_current = current_file.read_text().strip()
        except OSError:
            pass
    return {"runtime": runtime, "workers": workers, "elapsed_ms": round(elapsed, 3),
            "accepted": sum(bool(x.get("accepted")) for x in results),
            "completed": len(results), "cgroup_memory_peak_bytes": peak,
            "cgroup_memory_peak_before_bytes": peak_before,
            "cgroup_peak_reset_succeeded": peak_reset,
            "cgroup_peak_scope": ("dedicated-cgroup-experiment" if peak_reset else "ambient-lifetime-high-water-mark-not-attributable"),
            "cgroup_memory_current_before_bytes": before_current,
            "cgroup_memory_current_after_bytes": after_current}


def main() -> int:
    if shutil.which("node") is None:
        raise SystemExit("Node.js is required; no result claimed")
    if not PYTHON_RUNNER.is_file() or not JS_RUNNER.is_file():
        raise SystemExit("Run from a full checkout containing both OD-010 runners")
    print(json.dumps({"environment": {"platform": platform.platform(),
        "python": sys.version.split()[0], "node": subprocess.check_output(
            ["node", "--version"], text=True).strip(), "repeats": REPEATS,
        "workers": WORKERS}}, sort_keys=True))
    for runtime in ("python", "javascript"):
        print(json.dumps({"startup_baseline": startup_baseline(runtime)}, sort_keys=True))
        for case_id, raw in cases():
            for repeat in range(REPEATS):
                print(json.dumps(run_one(runtime, case_id, raw, repeat), sort_keys=True))
        # One representative wide input exposes concurrent allocation pressure.
        wide = json.dumps({f"k{i:06d}": i for i in range(50000)},
                          separators=(",", ":"), sort_keys=True).encode()
        for workers in WORKERS:
            print(json.dumps({"concurrency": run_concurrency(runtime, wide, workers)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
