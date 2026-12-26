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
import threading
import time
from pathlib import Path
from typing import Callable, TextIO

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


CHILD_OUTPUT_LIMIT_BYTES = 64 * 1024
CHILD_OUTPUT_READ_CHUNK_BYTES = 8 * 1024


def _drain_bounded_pipe(
    pipe: object, limit: int, result: dict[str, object], key: str
) -> None:
    """Drain a child pipe fully while retaining only its bounded trailing bytes."""
    retained = bytearray()
    while True:
        chunk = pipe.read(CHILD_OUTPUT_READ_CHUNK_BYTES)  # type: ignore[attr-defined]
        if not chunk:
            break
        retained.extend(chunk)
        if len(retained) > limit:
            del retained[: len(retained) - limit]
            result[f"{key}_truncated"] = True
    result[key] = bytes(retained)


def _bounded_terminate_and_reap(
    process: subprocess.Popen,
    terminate: Callable[[], None],
    *,
    wait_timeout: float = 5,
) -> bool:
    """Terminate a child and bound both attempts to reap its process handle."""
    terminate()
    try:
        process.wait(timeout=wait_timeout)
        return True
    except subprocess.TimeoutExpired:
        # A second kill is harmless and closes a narrow race with a child
        # that was still starting its exit path when the first signal ran.
        terminate()
        try:
            process.wait(timeout=wait_timeout)
            return True
        except subprocess.TimeoutExpired:
            return False


def _run_child_bounded(
    command: list[str], *, cwd: Path, timeout: int = 60,
    output_limit_bytes: int = CHILD_OUTPUT_LIMIT_BYTES,
) -> dict[str, object]:
    """Run a child with bounded stdout/stderr retention and continuous pipe draining.

    The reader threads prevent pipe-buffer deadlocks. On POSIX, a dedicated
    process session lets timeout cleanup terminate descendants that inherited
    the pipes as well as the direct child.
    """
    if output_limit_bytes <= 0:
        raise ValueError("output_limit_bytes must be positive")
    process = subprocess.Popen(
        command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=(os.name == "posix"),
    )
    captured: dict[str, object] = {
        "stdout": b"", "stderr": b"",
        "stdout_truncated": False, "stderr_truncated": False,
    }
    assert process.stdout is not None and process.stderr is not None
    readers = [
        threading.Thread(
            target=_drain_bounded_pipe,
            args=(process.stdout, output_limit_bytes, captured, "stdout"),
            daemon=True,
        ),
        threading.Thread(
            target=_drain_bounded_pipe,
            args=(process.stderr, output_limit_bytes, captured, "stderr"),
            daemon=True,
        ),
    ]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + timeout

    def terminate_group() -> None:
        if os.name == "posix":
            try:
                os.killpg(process.pid, 9)
            except ProcessLookupError:
                pass
        elif process.poll() is None:
            process.kill()

    try:
        returncode = process.wait(timeout=max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        _bounded_terminate_and_reap(process, terminate_group)
        for reader in readers:
            reader.join(timeout=5)
        raise

    # A direct child can exit while a descendant still owns an inherited pipe.
    # EOF is part of the same timeout budget, not an unbounded join afterward.
    for reader in readers:
        reader.join(timeout=max(0.0, deadline - time.monotonic()))
    if any(reader.is_alive() for reader in readers):
        _bounded_terminate_and_reap(process, terminate_group)
        for reader in readers:
            reader.join(timeout=5)
        raise subprocess.TimeoutExpired(command, timeout)

    captured["returncode"] = returncode
    captured["stdout"] = bytes(captured["stdout"]).decode("utf-8", errors="replace")
    captured["stderr"] = bytes(captured["stderr"]).decode("utf-8", errors="replace")
    return captured


MEASUREMENT_OUTCOMES = frozenset({
    "completed-child",
    "non-zero-exit",
    "timeout",
    "start-barrier-failure",
    "invalid-output",
    "decode-error",
    "process-launch-error",
})


def run_one(
    runtime: str, case_id: str, raw: bytes, repeat: int,
    start_barrier: threading.Barrier | None = None,
) -> dict[str, object]:
    raw_path: Path | None = None
    base = {"runtime": runtime, "case": case_id, "repeat": repeat}
    try:
        with tempfile.NamedTemporaryFile(
            prefix="od010-raw-", suffix=".json", delete=False
        ) as handle:
            handle.write(raw)
            raw_path = Path(handle.name)
        if start_barrier is not None:
            start_barrier.wait(timeout=60)
        started = time.perf_counter()
        result = _run_child_bounded(
            command_for(runtime, raw_path), cwd=ROOT, timeout=60
        )
        elapsed_ms = (time.perf_counter() - started) * 1000
        if result["stdout_truncated"]:
            return {
                **base,
                "accepted": False,
                "elapsed_ms": round(elapsed_ms, 3),
                "error_tail": "child stdout exceeded bounded capture limit",
                "stdout_truncated": True,
                "stderr_truncated": result["stderr_truncated"],
                "measurement_outcome": "invalid-output",
            }
        if result["returncode"] != 0:
            return {
                **base,
                "accepted": False,
                "elapsed_ms": round(elapsed_ms, 3),
                "error_tail": (result["stderr"] or result["stdout"])[-500:],
                "stdout_truncated": False,
                "stderr_truncated": result["stderr_truncated"],
                "measurement_outcome": "non-zero-exit",
            }
        try:
            child = json.loads(str(result["stdout"]).strip().splitlines()[-1])
        except (json.JSONDecodeError, UnicodeError):
            return {
                **base,
                "accepted": False,
                "elapsed_ms": round(elapsed_ms, 3),
                "error_tail": "child output could not be decoded as JSON",
                "measurement_outcome": "decode-error",
            }
        if not isinstance(child, dict) or not isinstance(child.get("accepted"), bool):
            return {
                **base,
                "accepted": False,
                "elapsed_ms": round(elapsed_ms, 3),
                "error_tail": "child output has an invalid result shape",
                "measurement_outcome": "invalid-output",
            }
        return {
            **base,
            "accepted": child["accepted"],
            "elapsed_ms": round(elapsed_ms, 3),
            "stdout_truncated": False,
            "stderr_truncated": result["stderr_truncated"],
            **child,
            "measurement_outcome": "completed-child",
        }
    except subprocess.TimeoutExpired:
        return {
            **base,
            "accepted": False,
            "elapsed_ms": 60000,
            "error_tail": "timeout",
            "measurement_outcome": "timeout",
        }
    except threading.BrokenBarrierError:
        return {
            **base,
            "accepted": False,
            "elapsed_ms": 0,
            "error_tail": "concurrency start barrier broken",
            "measurement_outcome": "start-barrier-failure",
        }
    except OSError as exc:
        return {
            **base,
            "accepted": False,
            "elapsed_ms": 0,
            "error_tail": f"process launch error: {exc}",
            "measurement_outcome": "process-launch-error",
        }
    except (ValueError, UnicodeError, IndexError, KeyError, TypeError) as exc:
        return {
            **base,
            "accepted": False,
            "elapsed_ms": 0,
            "error_tail": f"invalid child output: {exc}",
            "measurement_outcome": "invalid-output",
        }
    finally:
        if raw_path is not None:
            raw_path.unlink(missing_ok=True)


def _aggregate_child_cpu(results: list[dict[str, object]]) -> dict[str, object]:
    """Preserve child CPU counters and classify incomplete measurements."""
    process_cpu: list[dict[str, object]] = []
    missing_by_acceptance = {
        "accepted_true": 0,
        "accepted_false": 0,
        "acceptance_invalid": 0,
    }
    missing_by_execution_outcome = {
        outcome: 0 for outcome in sorted(MEASUREMENT_OUTCOMES)
    }
    missing_by_execution_outcome["outcome-unclassified"] = 0
    for item in results:
        user = item.get("cpu_user_microseconds")
        system = item.get("cpu_system_microseconds")
        accepted = item.get("accepted")
        if (
            isinstance(user, int)
            and not isinstance(user, bool)
            and user >= 0
            and isinstance(system, int)
            and not isinstance(system, bool)
            and system >= 0
            and isinstance(accepted, bool)
        ):
            process_cpu.append(
                {
                    "repeat": item.get("repeat"),
                    "accepted": accepted,
                    "cpu_user_microseconds": user,
                    "cpu_system_microseconds": system,
                }
            )
            continue

        category = (
            "accepted_true" if accepted is True
            else "accepted_false" if accepted is False
            else "acceptance_invalid"
        )
        missing_by_acceptance[category] += 1
        outcome = item.get("measurement_outcome")
        if not isinstance(outcome, str) or outcome not in MEASUREMENT_OUTCOMES:
            outcome = "outcome-unclassified"
        missing_by_execution_outcome[outcome] += 1

    return {
        "process_cpu": process_cpu,
        "cpu_measurement_count": len(process_cpu),
        "cpu_measurement_missing_count": len(results) - len(process_cpu),
        "cpu_measurement_missing_by_acceptance": missing_by_acceptance,
        "cpu_measurement_missing_by_execution_outcome": missing_by_execution_outcome,
        "cpu_user_microseconds_total": sum(
            int(item["cpu_user_microseconds"]) for item in process_cpu
        ),
        "cpu_system_microseconds_total": sum(
            int(item["cpu_system_microseconds"]) for item in process_cpu
        ),
    }


def startup_baseline(runtime: str) -> dict[str, object]:
    command = [sys.executable, "-c", "pass"] if runtime == "python" else ["node", "-e", ""]
    samples = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
        samples.append((time.perf_counter() - started) * 1000)
    return {"runtime": runtime, "samples_ms": [round(x, 3) for x in samples],
            "median_ms": round(statistics.median(samples), 3)}


def _unescape_mountinfo_path(value: str) -> str:
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def _resolve_cgroup_v2_leaf(
    membership: str, mountinfo: str
) -> tuple[Path | None, str]:
    """Map a unified membership path to a visible cgroup2 mount leaf."""
    if not membership.startswith("/") or ".." in Path(membership).parts:
        return None, "cgroup-v2-membership-path-invalid"

    member_path = Path(membership)
    candidates: set[Path] = set()
    visible_root_match = False
    for line in mountinfo.splitlines():
        fields = line.split()
        try:
            separator = fields.index("-")
        except ValueError:
            continue
        if (
            len(fields) <= max(separator + 1, 4)
            or fields[separator + 1] != "cgroup2"
        ):
            continue

        mount_root = Path(_unescape_mountinfo_path(fields[3]))
        mount_point = Path(_unescape_mountinfo_path(fields[4]))
        if (
            not mount_root.is_absolute()
            or not mount_point.is_absolute()
            or ".." in mount_root.parts
            or ".." in mount_point.parts
        ):
            continue
        try:
            relative = member_path.relative_to(mount_root)
        except ValueError:
            continue
        # A visible mount root is not an attributable experiment leaf.
        # Remember it across all views so another valid-looking mapping
        # cannot override a delegated-root view.
        if member_path == mount_root:
            visible_root_match = True
            continue

        try:
            resolved_mount = mount_point.resolve(strict=True)
            leaf = resolved_mount.joinpath(*relative.parts).resolve(strict=True)
            # Resolve before checking containment: a symlink beneath the mount
            # must not redirect an apparently valid membership outside it.
            leaf.relative_to(resolved_mount)
        except (OSError, RuntimeError, ValueError):
            continue
        if leaf.is_dir():
            candidates.add(leaf)

    if visible_root_match:
        return None, "current-process-is-in-visible-cgroup-root-not-a-dedicated-leaf"
    if len(candidates) > 1:
        return None, "cgroup-v2-membership-maps-to-multiple-visible-leaves"
    if len(candidates) == 1:
        return next(iter(candidates)), "resolved-current-process-cgroup-v2-leaf"
    return None, "cgroup-v2-membership-does-not-map-to-visible-mount"


def _current_cgroup_v2_leaf() -> tuple[Path | None, str]:
    """Resolve this process's unified membership through its cgroup2 mount."""
    try:
        membership_lines = Path("/proc/self/cgroup").read_text(encoding="utf-8").splitlines()
        membership = next(
            (
                line.split(":", 2)[2]
                for line in membership_lines
                if line.startswith("0::")
            ),
            None,
        )
        if not membership:
            return None, "unified-cgroup-v2-membership-unavailable"
        mountinfo = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
        return _resolve_cgroup_v2_leaf(membership, mountinfo)
    except (OSError, RuntimeError, StopIteration, ValueError) as exc:
        return None, f"cgroup-v2-membership-preflight-error:{type(exc).__name__}"


def cgroup_peak_file() -> tuple[Path | None, str]:
    # Ambient/root telemetry may be observed but is never attributable and is
    # never reset. Explicit opt-in is accepted only when /proc membership and
    # cgroup2 mount-root translation prove the configured leaf is ours.
    configured = os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH")
    if not configured:
        candidate = Path("/sys/fs/cgroup/memory.peak")
        if candidate.is_file():
            return candidate, "ambient-cgroup-observation-not-attributable"
        return None, "cgroup-memory-peak-unavailable"

    leaf, membership_status = _current_cgroup_v2_leaf()
    if leaf is None:
        return None, membership_status
    try:
        candidate = Path(configured).resolve(strict=True)
        current_file = (leaf / "memory.current").resolve(strict=True)
        expected_peak = (leaf / "memory.peak").resolve(strict=True)
        if candidate.name != "memory.peak" or candidate != expected_peak:
            return None, "configured-memory-peak-does-not-match-current-process-leaf"
        if current_file.parent != leaf or not current_file.is_file():
            return None, "current-process-cgroup-memory-current-unavailable"
        if not candidate.is_file():
            return None, "current-process-cgroup-memory-peak-unavailable"
        return candidate, "verified-configured-path-matches-current-process-cgroup-v2-leaf"
    except (OSError, RuntimeError, ValueError) as exc:
        return None, f"configured-cgroup-preflight-error:{type(exc).__name__}"


def _reset_cgroup_peak_handle(
    handle: TextIO, before_current: int | None
) -> tuple[int | None, int | None, bool]:
    """Reset and verify memory.peak using the same open file descriptor."""
    try:
        handle.seek(0)
        peak_before = int(handle.read().strip())
        if before_current is None:
            return peak_before, None, False

        handle.seek(0)
        handle.write("0")
        handle.flush()
        handle.seek(0)
        reset_value = int(handle.read().strip())
        verified = reset_value <= before_current and reset_value < peak_before
        return peak_before, reset_value, verified
    except (OSError, ValueError):
        return None, None, False


def run_concurrency(runtime: str, raw: bytes, workers: int, repeat: int) -> dict[str, object]:
    peak_file, attribution_preflight = cgroup_peak_file()
    before_current = None
    peak_reset = False
    peak_reset_value = None
    peak_before = None
    peak_handle: TextIO | None = None
    if peak_file:
        current_file = peak_file.with_name("memory.current")
        if current_file.exists():
            try:
                before_current = current_file.read_text().strip()
            except OSError:
                pass
        if os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH"):
            # memory.peak reset semantics are per open file descriptor. Keep
            # this descriptor alive through the experiment and read the final
            # peak through it; reopening the path would observe another FD's
            # high-water mark rather than this experiment's reset window.
            try:
                peak_handle = peak_file.open("r+")
                peak_before, peak_reset_value, peak_reset = (
                    _reset_cgroup_peak_handle(
                        peak_handle,
                        int(before_current) if before_current is not None else None,
                    )
                )
            except (OSError, ValueError):
                if peak_handle is not None:
                    peak_handle.close()
                    peak_handle = None
        else:
            try:
                peak_before = int(peak_file.read_text().strip())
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
            if peak_handle is not None:
                peak_handle.seek(0)
                peak = int(peak_handle.read().strip())
            else:
                peak = int(peak_file.read_text().strip())
            current_file = peak_file.with_name("memory.current")
            if current_file.exists():
                after_current = current_file.read_text().strip()
        except (OSError, ValueError):
            pass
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
    cpu_telemetry = _aggregate_child_cpu(results)
    return {
        "runtime": runtime,
        "workers": workers,
        **cpu_telemetry,
        "repeat": repeat,
        "elapsed_ms": round(elapsed, 3),
        "accepted": sum(item.get("accepted") is True for item in results),
        "completed": len(results),
        "process_peak_rss": process_peaks,
        "cgroup_memory_peak_bytes": peak,
        "cgroup_memory_peak_before_bytes": peak_before,
        "cgroup_peak_reset_succeeded": peak_reset,
        "cgroup_peak_reset_value_bytes": peak_reset_value,
        "cgroup_peak_reset_reason": (
            "verified-reset-readback-below-prior-peak-and-pre-reset-current"
            if peak_reset else (
                "reset-not-requested" if not os.environ.get("OD010_CGROUP_MEMORY_PEAK_PATH")
                else "reset-unverified-or-baseline-unavailable"
            )
        ),
        "cgroup_attribution_preflight": attribution_preflight,
        "cgroup_peak_scope": (
            "dedicated-cgroup-experiment" if peak_reset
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
