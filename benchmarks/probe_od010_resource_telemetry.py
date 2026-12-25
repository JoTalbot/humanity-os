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
import posixpath
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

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


def cgroup_peak_preflight(
    configured_path: str | None,
    *,
    cgroup_text: str | None = None,
    mountinfo_text: str | None = None,
) -> dict[str, object]:
    """Prove the configured memory.peak belongs to this process's cgroup-v2 leaf.

    Any missing, ambiguous, inaccessible, or mismatched mapping fails closed.
    Optional text arguments make the mount/cgroup mapping deterministic in tests.
    """
    if not configured_path:
        return {"eligible": False, "reason": "not-configured"}
    try:
        configured = Path(configured_path)
        if not configured.is_absolute():
            return {"eligible": False, "reason": "configured-path-must-be-absolute"}
        if cgroup_text is None:
            cgroup_text = Path("/proc/self/cgroup").read_text()
        if mountinfo_text is None:
            mountinfo_text = Path("/proc/self/mountinfo").read_text()

        memberships = [
            line[3:] for line in cgroup_text.splitlines() if line.startswith("0::")
        ]
        if len(memberships) != 1 or not memberships[0].startswith("/"):
            return {
                "eligible": False,
                "reason": "unified-cgroup-membership-missing-or-ambiguous",
            }
        membership = posixpath.normpath(memberships[0])
        if membership != memberships[0] or ".." in Path(membership).parts:
            return {"eligible": False, "reason": "invalid-unified-cgroup-membership"}

        mounts: list[tuple[str, str]] = []
        for line in mountinfo_text.splitlines():
            sections = line.split(" - ", 1)
            if len(sections) != 2:
                continue
            post_fields = sections[1].split()
            if not post_fields or post_fields[0] != "cgroup2":
                continue
            fields = sections[0].split()
            if len(fields) < 5:
                continue

            def unescape_mountinfo(value: str) -> str:
                return re.sub(
                    r"\\([0-7]{3})",
                    lambda match: chr(int(match.group(1), 8)),
                    value,
                )

            mounts.append((unescape_mountinfo(fields[3]), unescape_mountinfo(fields[4])))
        if len(mounts) != 1:
            return {"eligible": False, "reason": "cgroup2-mount-missing-or-ambiguous"}

        mount_root, mount_point = mounts[0]
        if not mount_root.startswith("/") or not mount_point.startswith("/"):
            return {"eligible": False, "reason": "invalid-cgroup2-mount-path"}
        mount_root = posixpath.normpath(mount_root)
        mount_point = posixpath.normpath(mount_point)
        try:
            if posixpath.commonpath((membership, mount_root)) != mount_root:
                return {
                    "eligible": False,
                    "reason": "membership-outside-cgroup2-mount-root",
                }
        except ValueError:
            return {"eligible": False, "reason": "invalid-cgroup2-mount-path"}

        relative = posixpath.relpath(membership, mount_root)
        expected_leaf = (
            Path(mount_point) if relative == "." else Path(mount_point, relative)
        ).resolve(strict=True)
        resolved_mount = Path(mount_point).resolve(strict=True)
        try:
            expected_leaf.relative_to(resolved_mount)
        except ValueError:
            return {"eligible": False, "reason": "resolved-leaf-escapes-cgroup2-mount"}
        if expected_leaf == resolved_mount:
            return {
                "eligible": False,
                "reason": "root-cgroup-is-not-an-isolated-leaf",
            }

        peak_path = configured.resolve(strict=True)
        if peak_path.name != "memory.peak" or not peak_path.is_file():
            return {"eligible": False, "reason": "configured-path-is-not-memory.peak"}
        if peak_path.parent != expected_leaf:
            return {
                "eligible": False,
                "reason": "configured-peak-does-not-match-current-process-cgroup",
            }
        current_path = expected_leaf / "memory.current"
        if not current_path.is_file():
            return {"eligible": False, "reason": "memory.current-missing"}
        resolved_current = current_path.resolve(strict=True)
        if (
            resolved_current.name != "memory.current"
            or resolved_current.parent != expected_leaf
        ):
            return {
                "eligible": False,
                "reason": "memory.current-does-not-match-current-process-cgroup",
            }
        int(resolved_current.read_text().strip())
        int(peak_path.read_text().strip())

        return {
            "eligible": True,
            "reason": "current-process-cgroup-v2-leaf-verified",
            "cgroup_leaf": str(expected_leaf),
            "memory_current_path": str(resolved_current),
            "memory_peak_path": str(peak_path),
            "membership": membership,
            "mount_root": mount_root,
            "mount_point": str(resolved_mount),
        }
    except (OSError, ValueError, IndexError):
        return {"eligible": False, "reason": "cgroup-preflight-unavailable-or-invalid"}


def cgroup_peak_file() -> Path | None:
    # Never infer an ambient/root cgroup. Explicit opt-in is still insufficient
    # until /proc membership and cgroup2 mount-root translation match the file.
    result = cgroup_peak_preflight(os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH"))
    return Path(str(result["memory_peak_path"])) if result.get("eligible") else None

def run_concurrency(runtime: str, raw: bytes, workers: int, repeat: int) -> dict[str, object]:
    attribution = cgroup_peak_preflight(os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH"))
    peak_file = (
        Path(str(attribution["memory_peak_path"]))
        if attribution.get("eligible")
        else None
    )
    before_current = None
    peak_reset = False
    peak_reset_value = None
    peak_before = None
    if peak_file:
        current_file = peak_file.with_name("memory.current")
        try:
            before_current = int(current_file.read_text().strip())
            peak_before = int(peak_file.read_text().strip())
            # A successful write and a value <= the old high-water mark are
            # not proof of reset: a no-op could return the old peak. Require
            # readback <= pre-reset live usage and strictly below old peak.
            peak_file.write_text("0")
            peak_reset_value = int(peak_file.read_text().strip())
            peak_reset = (
                peak_reset_value <= before_current and peak_reset_value < peak_before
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
            after_current = int(peak_file.with_name("memory.current").read_text().strip())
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
    reset_reason = (
        "verified-reset-readback-below-prior-peak-and-pre-reset-current"
        if peak_reset
        else (
            str(attribution["reason"])
            if not attribution.get("eligible")
            else "reset-unverified-or-permission-denied"
        )
    )
    return {
        "runtime": runtime,
        "workers": workers,
        "repeat": repeat,
        "elapsed_ms": round(elapsed, 3),
        "accepted": sum(bool(item.get("accepted")) for item in results),
        "completed": len(results),
        "process_peak_rss": process_peaks,
        "cgroup_memory_peak_bytes": peak,
        "cgroup_memory_peak_attributable_bytes": peak if peak_reset else None,
        "cgroup_memory_peak_before_bytes": peak_before,
        "cgroup_peak_reset_succeeded": peak_reset,
        "cgroup_peak_reset_value_bytes": peak_reset_value,
        "cgroup_peak_reset_reason": reset_reason,
        "cgroup_peak_attribution_eligible": bool(attribution.get("eligible")),
        "cgroup_peak_attribution_reason": str(attribution["reason"]),
        "cgroup_peak_attribution_leaf": attribution.get("cgroup_leaf"),
        "cgroup_peak_scope": (
            "dedicated-cgroup-experiment"
            if peak_reset
            else "lifetime-high-water-mark-not-attributable"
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
