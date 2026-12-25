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
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
PYTHON_RUNNER = ROOT / "probe_od010_json_conformance.py"
JS_RUNNER = ROOT / "probe_od010_json_conformance.mjs"
REPEATS = 5
CONCURRENCY_REPEATS = 5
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


def run_one(
    runtime: str, case_id: str, raw: bytes, repeat: int,
    start_barrier: threading.Barrier | None = None,
) -> dict[str, object]:
    with tempfile.NamedTemporaryFile(prefix="od010-raw-", suffix=".json", delete=False) as handle:
        handle.write(raw)
        raw_path = Path(handle.name)
    try:
        if start_barrier is not None:
            start_barrier.wait(timeout=60)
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
    except threading.BrokenBarrierError:
        return {"runtime": runtime, "case": case_id, "repeat": repeat,
                "accepted": False, "elapsed_ms": 0, "error_tail": "concurrency start barrier broken"}
    except (OSError, ValueError, UnicodeError, IndexError) as exc:
        return {"runtime": runtime, "case": case_id, "repeat": repeat,
                "accepted": False, "elapsed_ms": 0, "error_tail": f"harness error: {exc}"}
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


def _unescape_mountinfo(value: str) -> str:
    return re.sub(
        r"\\([0-7]{3})",
        lambda match: chr(int(match.group(1), 8)),
        value,
    )


def cgroup_peak_preflight() -> tuple[Path | None, str]:
    """Return memory.peak only when it maps to this process's cgroup-v2 leaf."""
    configured = os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH")
    if not configured:
        return None, "reset-not-requested"
    candidate_input = Path(configured)
    if candidate_input.name != "memory.peak":
        return None, "configured-path-is-not-memory.peak"

    try:
        membership_lines = Path("/proc/self/cgroup").read_text(encoding="utf-8").splitlines()
        unified = [line[3:] for line in membership_lines if line.startswith("0::")]
        if len(unified) != 1:
            return None, "unified-cgroup-v2-membership-not-unique"
        membership = PurePosixPath(unified[0])
        if not membership.is_absolute() or ".." in membership.parts:
            return None, "invalid-unified-cgroup-v2-membership"

        mountinfo = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
        for line in mountinfo.splitlines():
            if " - " not in line:
                continue
            left, right = line.split(" - ", 1)
            left_fields = left.split()
            right_fields = right.split()
            if len(left_fields) < 5 or not right_fields or right_fields[0] != "cgroup2":
                continue

            mount_root = PurePosixPath(_unescape_mountinfo(left_fields[3]))
            mount_point = Path(_unescape_mountinfo(left_fields[4]))
            try:
                relative = membership.relative_to(mount_root)
            except ValueError:
                continue

            leaf = (mount_point / Path(*relative.parts)).resolve(strict=True)
            resolved_mount = mount_point.resolve(strict=True)
            if leaf == resolved_mount:
                return None, "refusing-cgroup-mount-root"
            candidate = candidate_input.resolve(strict=True)
            if candidate.name != "memory.peak" or candidate.parent != leaf:
                continue

            current_file = leaf / "memory.current"
            processes_file = leaf / "cgroup.procs"
            if not current_file.is_file() or not processes_file.is_file():
                return None, "cgroup-leaf-missing-current-or-process-membership"
            process_ids = {
                item.strip()
                for item in processes_file.read_text(encoding="ascii").splitlines()
                if item.strip()
            }
            if str(os.getpid()) not in process_ids:
                return None, "current-process-not-listed-in-cgroup-leaf"
            return candidate, "verified-current-process-cgroup-v2-leaf"

        return None, "configured-path-does-not-match-current-cgroup-v2-leaf"
    except (OSError, ValueError, RuntimeError, IndexError):
        return None, "cgroup-v2-membership-or-mount-resolution-failed"


def run_concurrency(runtime: str, raw: bytes, workers: int, repeat: int) -> dict[str, object]:
    peak_file, preflight_reason = cgroup_peak_preflight()
    before_current = None
    peak_reset = False
    peak_reset_value = None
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
        # ambient/root cgroup used by other workloads. Read back the value so
        # a successful write alone is not mistaken for a verified reset.
        if peak_file:
            try:
                # A successful write and a value <= the old high-water mark
                # are not proof of reset: a no-op could return the old peak.
                # Require the readback to be bounded by the pre-reset live
                # usage sample and strictly below the prior high-water mark.
                if peak_before is not None and before_current is not None:
                    peak_file.write_text("0")
                    peak_reset_value = int(peak_file.read_text().strip())
                    peak_reset = (
                        peak_reset_value <= int(before_current)
                        and peak_reset_value < peak_before
                    )
            except (OSError, ValueError):
                pass

    started = time.perf_counter()
    start_barrier = threading.Barrier(workers + 1)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(
                run_one, runtime, f"concurrency-{workers}", raw, repeat * workers + index,
                start_barrier,
            )
            for index in range(workers)
        ]
        try:
            # Every worker has written its input file and is waiting immediately
            # before subprocess launch. Release them together to maximize overlap.
            start_barrier.wait(timeout=60)
        except threading.BrokenBarrierError:
            pass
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
        except (OSError, ValueError):
            pass
    process_peaks = [
        {
            "peak_rss_bytes": int(item["peak_rss_bytes"]),
            "peak_rss_raw": int(item["peak_rss_raw"]),
            "peak_rss_raw_unit": str(item["peak_rss_raw_unit"]),
        }
        for item in results
        if isinstance(item.get("peak_rss_bytes"), (int, float))
        and isinstance(item.get("peak_rss_raw"), (int, float))
        and isinstance(item.get("peak_rss_raw_unit"), str)
    ]
    return {
        "runtime": runtime,
        "workers": workers,
        "repeat": repeat,
        "elapsed_ms": round(elapsed, 3),
        "accepted": sum(bool(item.get("accepted")) for item in results),
        "completed": len(results),
        "process_peak_rss": process_peaks,
        "cgroup_memory_peak_bytes": peak,
        "cgroup_memory_peak_before_bytes": peak_before,
        "cgroup_peak_preflight": preflight_reason,
        "cgroup_peak_reset_succeeded": peak_reset,
        "cgroup_peak_reset_value_bytes": peak_reset_value,
        "cgroup_peak_reset_reason": (
            "verified-reset-readback-below-prior-peak-and-pre-reset-current"
            if peak_reset else (
                "reset-not-requested" if not os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH")
                else "reset-unverified-or-baseline-unavailable"
            )
        ),
        "cgroup_peak_scope": (
            "dedicated-cgroup-experiment" if peak_reset
            else "not-attributable-without-verified-cgroup-membership-and-reset"
        ),
        "cgroup_memory_current_before_bytes": before_current,
        "cgroup_memory_current_after_bytes": after_current,
    }


def main() -> int:
    if shutil.which("node") is None:
        raise SystemExit("Node.js is required; no result claimed")
    if not PYTHON_RUNNER.is_file() or not JS_RUNNER.is_file():
        raise SystemExit("Run from a full checkout containing both OD-010 runners")
    print(json.dumps({"environment": {"platform": platform.platform(),
        "python": sys.version.split()[0], "node": subprocess.check_output(
            ["node", "--version"], text=True).strip(), "repeats": REPEATS,
        "workers": WORKERS, "concurrency_repeats": CONCURRENCY_REPEATS}}, sort_keys=True))
    for runtime in ("python", "javascript"):
        print(json.dumps({"startup_baseline": startup_baseline(runtime)}, sort_keys=True))
        for case_id, raw in cases():
            for repeat in range(REPEATS):
                print(json.dumps(run_one(runtime, case_id, raw, repeat), sort_keys=True))
        # One representative wide input exposes concurrent allocation pressure.
        wide = json.dumps({f"k{i:06d}": i for i in range(50000)},
                          separators=(",", ":"), sort_keys=True).encode()
        for workers in WORKERS:
            for repeat in range(CONCURRENCY_REPEATS):
                print(json.dumps({"concurrency": run_concurrency(runtime, wide, workers, repeat)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
