"""Measure aggregate RSS across independent synthetic upload worker processes.

Linux-only research probe, not an ASGI, parser, SQLite, or production test.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import statistics
import tempfile
from pathlib import Path

MIB = 1024 * 1024
STRATEGIES = ("list-join", "bytearray-bytes", "spooled")


def _kib(pid: int, field: str) -> int:
    for line in Path(f"/proc/{pid}/status").read_text(encoding="ascii").splitlines():
        if line.startswith(f"{field}:"):
            return int(line.split()[1])
    raise RuntimeError(f"{field} unavailable for PID {pid}")


def _parts(size: int, chunk: int):
    for offset in range(0, size, chunk):
        yield b"x" * min(chunk, size - offset)


def _digest(size: int, chunk: int) -> str:
    value = hashlib.sha256()
    for part in _parts(size, chunk):
        value.update(part)
    return value.hexdigest()


def _buffer(strategy: str, size: int, chunk: int, threshold: int):
    expected = _digest(size, chunk)
    if strategy == "list-join":
        chunks = list(_parts(size, chunk))
        payload = b"".join(chunks)
        valid = len(payload) == size and hashlib.sha256(payload).hexdigest() == expected
        retained = (chunks, payload)
        disk_bytes = 0
    elif strategy == "bytearray-bytes":
        value = bytearray()
        for part in _parts(size, chunk):
            value.extend(part)
        payload = bytes(value)
        valid = len(payload) == size and hashlib.sha256(payload).hexdigest() == expected
        retained = payload
        disk_bytes = 0
    elif strategy == "spooled":
        payload = tempfile.SpooledTemporaryFile(max_size=threshold, mode="w+b")
        for part in _parts(size, chunk):
            payload.write(part)
        payload.seek(0)
        digest = hashlib.sha256()
        total = 0
        while part := payload.read(chunk):
            total += len(part)
            digest.update(part)
        valid = total == size and digest.hexdigest() == expected
        payload.seek(0)
        retained = payload
        disk_bytes = os.fstat(payload.fileno()).st_size if size > threshold else 0
    else:
        raise ValueError(f"unknown strategy: {strategy}")
    if not valid:
        raise AssertionError(f"{strategy}: byte count or SHA-256 mismatch")
    return retained, disk_bytes


def _worker(strategy, size, chunk, threshold, concurrency, ready, release):
    pid = os.getpid()
    baseline_rss = _kib(pid, "VmRSS")
    baseline_hwm = _kib(pid, "VmHWM")
    retained = []
    disk_bytes = 0
    for _ in range(concurrency):
        item, disk = _buffer(strategy, size, chunk, threshold)
        retained.append(item)
        disk_bytes += disk
    ready.put({
        "pid": pid,
        "baseline_rss_kib": baseline_rss,
        "baseline_hwm_kib": baseline_hwm,
        "disk_bytes": disk_bytes,
        "verified_uploads": len(retained),
    })
    if not release.wait(timeout=60):
        raise TimeoutError("parent did not release retained buffers")
    for item in retained:
        if hasattr(item, "close"):
            item.close()


def _sample(args, strategy):
    ctx = mp.get_context("spawn")
    ready = ctx.Queue()
    release = ctx.Event()
    workers = [
        ctx.Process(target=_worker, args=(
            strategy, args.size_mib * MIB, args.chunk_kib * 1024,
            args.spool_threshold_mib * MIB, args.concurrency_per_worker,
            ready, release,
        ))
        for _ in range(args.worker_processes)
    ]
    for worker in workers:
        worker.start()
    try:
        snapshots = [ready.get(timeout=90) for _ in workers]
        rss_now = sum(_kib(row["pid"], "VmRSS") for row in snapshots)
        hwm_delta = sum(
            max(0, _kib(row["pid"], "VmHWM") - row["baseline_hwm_kib"])
            for row in snapshots
        )
        baseline = sum(row["baseline_rss_kib"] for row in snapshots)
        disk = sum(row["disk_bytes"] for row in snapshots)
        release.set()
        for worker in workers:
            worker.join(timeout=30)
        failures = [worker.exitcode for worker in workers if worker.exitcode != 0]
        if failures:
            raise RuntimeError(f"worker exit codes: {failures}")
        return {
            "strategy": strategy,
            "worker_processes": args.worker_processes,
            "concurrency_per_worker": args.concurrency_per_worker,
            "inflight_uploads": args.worker_processes * args.concurrency_per_worker,
            "aggregate_source_mib": args.size_mib * args.worker_processes * args.concurrency_per_worker,
            "aggregate_worker_rss_delta_mib": round(max(0, rss_now - baseline) / 1024, 2),
            "sum_worker_hwm_delta_mib": round(hwm_delta / 1024, 2),
            "temporary_disk_bytes": disk,
            "integrity": "verified",
        }
    finally:
        release.set()
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            worker.join(timeout=5)
        ready.close()
        ready.join_thread()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, default=8)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--worker-processes", type=int, default=2)
    parser.add_argument("--concurrency-per-worker", type=int, default=2)
    parser.add_argument("--spool-threshold-mib", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    values = (args.size_mib, args.chunk_kib, args.worker_processes,
              args.concurrency_per_worker, args.spool_threshold_mib, args.repeats)
    if min(values) < 1 or max(args.worker_processes, args.concurrency_per_worker) > 8:
        parser.error("values must be positive; process count and per-worker concurrency are capped at 8")
    if args.size_mib * args.worker_processes * args.concurrency_per_worker > 256:
        parser.error("aggregate synthetic source bytes are limited to 256 MiB")
    if not Path("/proc/self/status").exists():
        parser.error("Linux /proc is required")

    results = []
    for strategy in STRATEGIES:
        samples = [_sample(args, strategy) for _ in range(args.repeats)]
        deltas = [row["aggregate_worker_rss_delta_mib"] for row in samples]
        results.append({
            "strategy": strategy,
            "median_aggregate_rss_delta_mib": round(statistics.median(deltas), 2),
            "max_aggregate_rss_delta_mib": max(deltas),
            "samples": samples,
        })
    print(json.dumps({
        "benchmark": "synthetic-upload-multiworker-process-rss",
        "python": os.sys.version.split()[0],
        "worker_processes": args.worker_processes,
        "concurrency_per_worker": args.concurrency_per_worker,
        "source_mib_per_upload": args.size_mib,
        "spool_threshold_mib": args.spool_threshold_mib,
        "measurement": "sum child VmRSS while buffers are retained; per-child baseline subtraction",
        "rss_semantics": "Summed VmRSS is a process-accounting envelope, not unique physical memory; shared pages may be counted once per worker. Use PSS/USS-aware measurements for physical-memory attribution.",
        "limitations": [
            "synthetic repeated-byte buffers; not ASGI, parser/OCR, SQLite, or production load",
            "parent process and kernel page cache are excluded",
            "VmRSS and VmHWM can count shared pages in each process; their sum is not PSS/USS or unique physical memory",
            "VmRSS is sampled; per-child VmHWM deltas are reported separately",
            "temporary-file accounting is filesystem-specific",
        ],
        "results": results,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
