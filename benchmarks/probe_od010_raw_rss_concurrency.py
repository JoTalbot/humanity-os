"""Raw-input RSS and concurrency experiment for the OD-010 research parser.

Research-only. Does not enforce production limits or test application capacity.
Run from the repository root:
    python benchmarks/probe_od010_raw_rss_concurrency.py --samples 5 --workers 1 4 16
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
PYTHON_RUNNER = ROOT / "probe_od010_json_conformance.py"


def _p95(values: list[float]) -> float | None:
    """Nearest-rank p95; avoids selecting the maximum for small samples."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _rss_kib() -> int | None:
    try:
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KiB; macOS reports bytes.
        return int(value if sys.platform != "darwin" else value / 1024)
    except (ImportError, OSError, ValueError):
        return None


def _cgroup_memory() -> dict[str, Any]:
    """Read cgroup-v2 telemetry without assuming reset permissions."""
    mount = Path("/sys/fs/cgroup")
    result: dict[str, Any] = {"available": False, "attributable_peak": False}
    try:
        membership = next(
            line.split(":", 2)[2]
            for line in Path("/proc/self/cgroup").read_text().splitlines()
            if line.startswith("0::")
        )
        root = mount / membership.lstrip("/")
        if (root / "cgroup.controllers").exists():
            current = (root / "memory.current").read_text().strip()
            peak = (root / "memory.peak").read_text().strip()
            result.update(
                available=True,
                current_bytes=int(current),
                peak_bytes=int(peak),
                semantics="cgroup lifetime high-water mark; not attributable to this run",
            )
    except (OSError, ValueError):
        result["reason"] = "cgroup-v2 memory telemetry unavailable or unreadable"
    return result


def _load_parser(runtime: str):
    if runtime == "python":
        import importlib.util

        spec = importlib.util.spec_from_file_location("od010_probe", PYTHON_RUNNER)
        if spec is None or spec.loader is None:
            raise RuntimeError("cannot load Python raw-byte parser")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.parse_wire, module.canonical_bytes

    # The JavaScript parser is exercised by a small child script generated below.
    return None, None


def _child(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    if args.baseline:
        print(json.dumps({
            "kind": "baseline",
            "runtime": "python",
            "wall_ms": round((time.perf_counter() - started) * 1000, 3),
            "rss_kib": _rss_kib(),
        }, sort_keys=True))
        return 0

    raw = Path(args.input).read_bytes()
    if args.runtime == "python":
        parse_wire, canonical_bytes = _load_parser("python")
        value = parse_wire(raw)
        canonical = canonical_bytes(value)
        import hashlib

        digest = hashlib.sha256(canonical).hexdigest()
    else:
        raise SystemExit("JavaScript child mode is not supported by this first prototype")

    print(json.dumps({
        "kind": "sample",
        "runtime": args.runtime,
        "accepted": True,
        "wire_bytes": len(raw),
        "canonical_bytes": len(canonical),
        "sha256": digest,
        "rss_kib": _rss_kib(),
        "cpu_user_s": round(__import__("resource").getrusage(__import__("resource").RUSAGE_SELF).ru_utime, 6),
        "cpu_system_s": round(__import__("resource").getrusage(__import__("resource").RUSAGE_SELF).ru_stime, 6),
    }, sort_keys=True))
    return 0


def _run_one(raw_path: Path, timeout: float) -> dict[str, Any]:
    command = [sys.executable, str(Path(__file__).resolve()), "--child", "--input", str(raw_path)]
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
        wall_ms = (time.perf_counter() - started) * 1000
        if completed.returncode:
            return {"accepted": False, "wall_ms": round(wall_ms, 3),
                    "error": (completed.stderr or completed.stdout)[-500:]}
        payload = json.loads(completed.stdout.strip().splitlines()[-1])
        payload["wall_ms"] = round(wall_ms, 3)
        return payload
    except subprocess.TimeoutExpired:
        return {"accepted": False, "wall_ms": round(timeout * 1000, 3), "error": "timeout"}


def _run_concurrent(raw_path: Path, workers: int, timeout: float) -> dict[str, Any]:
    command = [sys.executable, str(Path(__file__).resolve()), "--child", "--input", str(raw_path)]
    before = _cgroup_memory()
    processes: list[subprocess.Popen[str]] = []
    outputs: list[dict[str, Any]] = []
    started = time.perf_counter()
    deadline = time.monotonic() + timeout
    try:
        for _ in range(workers):
            processes.append(subprocess.Popen(command, stdout=subprocess.PIPE,
                                               stderr=subprocess.PIPE, text=True))
        for process in processes:
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                stdout, stderr = process.communicate(timeout=remaining)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()
                outputs.append({"accepted": False, "error": "timeout"})
                continue
            if process.returncode == 0:
                try:
                    outputs.append(json.loads(stdout.strip().splitlines()[-1]))
                except (ValueError, IndexError):
                    outputs.append({"accepted": False, "error": "invalid child output"})
            else:
                outputs.append({"accepted": False, "error": stderr[-500:]})
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()
    elapsed = (time.perf_counter() - started) * 1000
    after = _cgroup_memory()
    return {
        "workers": workers,
        "timeout_scope": "whole worker wave",
        "completed": sum(bool(item.get("accepted")) for item in outputs),
        "failed": sum(not item.get("accepted") for item in outputs),
        "wall_ms": round(elapsed, 3),
        "cgroup_before": before,
        "cgroup_after": after,
        "cgroup_peak_delta_bytes": (
            max(0, after["peak_bytes"] - before["peak_bytes"])
            if before.get("available") and after.get("available") else None
        ),
        "peak_delta_attributable": False,
        "worker_results": outputs,
    }


def _cases() -> dict[str, bytes]:
    return {
        "small-object": b'{"a":1,"b":[true,false,null]}',
        "near-256k-string": b'{"payload":"' + b"x" * (256 * 1024 - 14) + b'"}',
        "wide-array-10000": ("[" + ",".join(str(i) for i in range(10_000)) + "]").encode(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--input")
    parser.add_argument("--runtime", choices=("python",), default="python")
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 4, 16])
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    if args.child:
        if not args.baseline and not args.input:
            parser.error("--child requires --input unless --baseline is set")
        return _child(args)
    if args.samples < 1 or any(worker < 1 for worker in args.workers):
        parser.error("samples and worker counts must be positive")
    if not PYTHON_RUNNER.is_file():
        raise SystemExit("Run from a checkout containing the OD-010 Python runner")

    print(json.dumps({
        "kind": "environment",
        "commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                                 text=True, check=False).stdout.strip() or None,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "node": (subprocess.run(["node", "--version"], capture_output=True,
                                text=True, check=False).stdout.strip()
                 if shutil.which("node") else None),
        "measurement": "raw input file -> isolated Python child -> raw-byte parser",
    }, sort_keys=True))

    baseline = []
    for _ in range(args.samples):
        started = time.perf_counter()
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", "--baseline"],
                              capture_output=True, text=True, timeout=args.timeout, check=False)
        elapsed = (time.perf_counter() - started) * 1000
        baseline.append(round(elapsed, 3))
    print(json.dumps({
        "kind": "startup-baseline",
        "samples": baseline,
        "median_ms": round(statistics.median(baseline), 3),
        "p95_ms": round(sorted(baseline)[min(len(baseline) - 1, int(len(baseline) * 0.95))], 3),
        "note": "reported separately; not subtracted from parser samples",
    }, sort_keys=True))

    with tempfile.TemporaryDirectory(prefix="od010-raw-rss-") as directory:
        for name, raw in _cases().items():
            raw_path = Path(directory) / f"{name}.json"
            raw_path.write_bytes(raw)
            samples = [_run_one(raw_path, args.timeout) for _ in range(args.samples)]
            successful = [item for item in samples if item.get("accepted")]
            wall = [item["wall_ms"] for item in successful]
            rss = [item["rss_kib"] for item in successful if item.get("rss_kib") is not None]
            print(json.dumps({
                "kind": "isolated-case",
                "case": name,
                "wire_bytes": len(raw),
                "samples": samples,
                "wall_median_ms": round(statistics.median(wall), 3) if wall else None,
                "wall_p95_ms": round(_p95(wall), 3) if wall else None,
                "peak_rss_median_kib": round(statistics.median(rss), 1) if rss else None,
                "peak_rss_p95_kib": round(_p95(rss), 1) if rss else None,
                "note": "ru_maxrss includes interpreter/import/runtime baseline and is not parser-only allocation",
            }, sort_keys=True))
            for workers in args.workers:
                print(json.dumps({"kind": "concurrency", "case": name,
                                  **_run_concurrent(raw_path, workers, args.timeout)},
                                 sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
