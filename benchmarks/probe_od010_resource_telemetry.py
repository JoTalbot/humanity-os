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


def cgroup_peak_preflight(
    configured_path: str | None = None,
    *,
    cgroup_text: str | None = None,
    mountinfo_text: str | None = None,
    cgroup_procs_text: str | None = None,
    pid: int | None = None,
) -> tuple[Path | None, str]:
    """Return memory.peak only when proc metadata proves the current cgroup leaf.

    This proves process membership and path correspondence, not exclusivity of
    the leaf. The operator must still use a disposable cgroup with no unrelated
    processes. Optional text/pid arguments keep the mapping deterministic in tests.
    """
    configured = (
        os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH")
        if configured_path is None
        else configured_path
    )
    if not configured:
        return None, "not-configured"

    try:
        configured_input = Path(configured)
        if not configured_input.is_absolute():
            return None, "configured-path-must-be-absolute"
        if configured_input.name != "memory.peak":
            return None, "configured-path-is-not-memory.peak"

        if cgroup_text is None:
            cgroup_text = Path("/proc/self/cgroup").read_text(encoding="utf-8")
        if mountinfo_text is None:
            mountinfo_text = Path("/proc/self/mountinfo").read_text(encoding="utf-8")

        memberships = [
            line[3:] for line in cgroup_text.splitlines() if line.startswith("0::")
        ]
        if len(memberships) != 1:
            return None, "unified-cgroup-membership-missing-or-ambiguous"
        membership_text = memberships[0]
        membership = PurePosixPath(membership_text)
        if (
            not membership.is_absolute()
            or ".." in membership.parts
            or str(membership) != membership_text
        ):
            return None, "invalid-unified-cgroup-membership"

        mounts: list[tuple[PurePosixPath, Path]] = []
        for line in mountinfo_text.splitlines():
            if " - " not in line:
                continue
            left, right = line.split(" - ", 1)
            left_fields = left.split()
            right_fields = right.split()
            if len(left_fields) < 5 or not right_fields or right_fields[0] != "cgroup2":
                continue
            mount_root = PurePosixPath(_unescape_mountinfo(left_fields[3]))
            mount_point = Path(_unescape_mountinfo(left_fields[4]))
            if (
                not mount_root.is_absolute()
                or ".." in mount_root.parts
                or not mount_point.is_absolute()
            ):
                return None, "invalid-cgroup2-mount-path"
            mounts.append((mount_root, mount_point))

        if len(mounts) != 1:
            return None, "cgroup2-mount-missing-or-ambiguous"

        mount_root, mount_point = mounts[0]
        try:
            relative = membership.relative_to(mount_root)
        except ValueError:
            return None, "membership-outside-cgroup2-mount-root"

        relative_path = Path(*relative.parts) if relative.parts else Path(".")
        resolved_mount = mount_point.resolve(strict=True)
        leaf = (mount_point / relative_path).resolve(strict=True)
        try:
            leaf.relative_to(resolved_mount)
        except ValueError:
            return None, "resolved-leaf-escapes-cgroup2-mount"
        if leaf == resolved_mount:
            return None, "refusing-cgroup-mount-root"

        candidate = configured_input.resolve(strict=True)
        if candidate.name != "memory.peak" or not candidate.is_file():
            return None, "configured-path-is-not-memory.peak"
        if candidate.parent != leaf:
            return None, "configured-path-does-not-match-current-cgroup-v2-leaf"

        current_file = leaf / "memory.current"
        processes_file = leaf / "cgroup.procs"
        resolved_current = current_file.resolve(strict=True)
        resolved_processes = processes_file.resolve(strict=True)
        if (
            resolved_current.name != "memory.current"
            or resolved_current.parent != leaf
            or resolved_processes.name != "cgroup.procs"
            or resolved_processes.parent != leaf
        ):
            return None, "cgroup-membership-or-current-file-escapes-leaf"

        if cgroup_procs_text is None:
            cgroup_procs_text = resolved_processes.read_text(encoding="ascii")
        expected_pid = os.getpid() if pid is None else pid
        process_ids = {
            item.strip()
            for item in cgroup_procs_text.splitlines()
            if item.strip()
        }
        if str(expected_pid) not in process_ids:
            return None, "current-process-not-listed-in-cgroup-leaf"

        # Do not read either memory counter until process membership is proven.
        current_value = int(resolved_current.read_text(encoding="ascii").strip())
        peak_value = int(candidate.read_text(encoding="ascii").strip())
        if current_value < 0 or peak_value < 0:
            return None, "cgroup-memory-counters-invalid"

        return candidate, "verified-current-process-cgroup-v2-leaf"
    except (OSError, ValueError, RuntimeError, IndexError):
        return None, "cgroup-v2-membership-or-mount-resolution-failed"


def _read_peak_fd(handle) -> int:
    """Read memory.peak through an already-open descriptor."""
    handle.seek(0)
    return int(handle.read().strip())


def _reset_peak_fd(handle, before_current: int) -> tuple[int, int, bool]:
    """Reset and verify memory.peak through one persistent file descriptor."""
    peak_before = _read_peak_fd(handle)
    handle.seek(0)
    handle.write("0")
    handle.flush()
    # cgroup v2 scopes memory.peak reset state to this same open FD.
    peak_reset_value = _read_peak_fd(handle)
    verified = (
        before_current >= 0
        and peak_before >= 0
        and peak_reset_value >= 0
        and peak_reset_value <= before_current
        and peak_reset_value < peak_before
    )
    return peak_before, peak_reset_value, verified


def run_concurrency(runtime: str, raw: bytes, workers: int, repeat: int) -> dict[str, object]:
    attribution = cgroup_peak_preflight()
    peak_file, preflight_reason = attribution
    current_file = peak_file.with_name("memory.current") if peak_file else None
    peak_handle = None
    before_current = None
    peak_reset = False
    peak_reset_value = None
    peak_before = None
    peak = None
    after_current = None

    if peak_file and current_file:
        try:
            # Keep this descriptor open through reset, workload, and final read.
            # memory.peak's high-water reset is per-FD, not per pathname.
            before_current = int(current_file.read_text(encoding="ascii").strip())
            peak_handle = peak_file.open("r+", encoding="ascii")
            peak_before, peak_reset_value, peak_reset = _reset_peak_fd(
                peak_handle, before_current
            )
        except (OSError, ValueError):
            if peak_handle is not None:
                peak_handle.close()
                peak_handle = None

    try:
        started = time.perf_counter()
        start_barrier = threading.Barrier(workers + 1)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(
                    run_one,
                    runtime,
                    f"concurrency-{workers}",
                    raw,
                    repeat * workers + index,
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

        if peak_handle is not None:
            try:
                # This final observation must use the descriptor that was reset.
                peak = _read_peak_fd(peak_handle)
            except (OSError, ValueError):
                peak = None
                peak_reset = False
            try:
                after_current = int(
                    current_file.read_text(encoding="ascii").strip()
                )
            except (OSError, ValueError):
                after_current = None
    finally:
        if peak_handle is not None:
            peak_handle.close()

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
        "verified-same-fd-reset-readback-below-prior-peak-and-pre-reset-current"
        if peak_reset and peak is not None
        else (
            preflight_reason
            if peak_file is None
            else "reset-or-same-fd-final-read-unverified"
        )
    )
    attributable_peak = peak if peak_reset and peak is not None else None
    return {
        "runtime": runtime,
        "workers": workers,
        "repeat": repeat,
        "elapsed_ms": round(elapsed, 3),
        "accepted": sum(bool(item.get("accepted")) for item in results),
        "completed": len(results),
        "process_peak_rss": process_peaks,
        "cgroup_memory_peak_bytes": peak,
        "cgroup_memory_peak_attributable_bytes": attributable_peak,
        "cgroup_memory_peak_before_bytes": peak_before,
        "cgroup_peak_preflight": preflight_reason,
        "cgroup_peak_reset_succeeded": bool(peak_reset and peak is not None),
        "cgroup_peak_reset_value_bytes": peak_reset_value,
        "cgroup_peak_reset_reason": reset_reason,
        "cgroup_peak_scope": (
            "verified-current-process-cgroup-leaf"
            if attributable_peak is not None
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
