"""Measure process high-water RSS for synthetic upload-buffer strategies.

Each strategy/repetition runs in a fresh interpreter. This is a local buffer
benchmark, not an ASGI, parser, SQLite, or production-load benchmark.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path


MIB = 1024 * 1024
STRATEGIES = ("list-join", "bytearray", "spooled")


def _rss_high_water_bytes() -> int:
    """Return process peak RSS in bytes, preferring Linux VmHWM."""
    try:
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == "darwin" else value * 1024)


def _parts(source_bytes: int, chunk_bytes: int):
    for offset in range(0, source_bytes, chunk_bytes):
        yield b"x" * min(chunk_bytes, source_bytes - offset)


def _build(strategy: str, source_bytes: int, chunk_bytes: int, stack: ExitStack):
    if strategy == "list-join":
        chunks = list(_parts(source_bytes, chunk_bytes))
        return chunks, b"".join(chunks)
    if strategy == "bytearray":
        payload = bytearray()
        for part in _parts(source_bytes, chunk_bytes):
            payload.extend(part)
        return payload
    if strategy == "spooled":
        payload = stack.enter_context(
            tempfile.SpooledTemporaryFile(max_size=_WORKER_THRESHOLD, mode="w+b")
        )
        for part in _parts(source_bytes, chunk_bytes):
            payload.write(part)
        payload.seek(0)
        return payload
    raise ValueError(f"unknown strategy: {strategy}")


def _expected_digest(source_bytes: int, chunk_bytes: int) -> str:
    digest = hashlib.sha256()
    for part in _parts(source_bytes, chunk_bytes):
        digest.update(part)
    return digest.hexdigest()


def _verify(strategy: str, payload, source_bytes: int, chunk_bytes: int) -> None:
    expected = _expected_digest(source_bytes, chunk_bytes)
    if strategy == "list-join":
        chunks, joined = payload
        if sum(map(len, chunks)) != source_bytes:
            raise AssertionError("chunk-list byte count mismatch")
        actual_bytes = len(joined)
        actual_digest = hashlib.sha256(joined).hexdigest()
    elif strategy == "bytearray":
        actual_bytes = len(payload)
        actual_digest = hashlib.sha256(payload).hexdigest()
    else:
        actual_bytes = 0
        digest = hashlib.sha256()
        payload.seek(0)
        while part := payload.read(chunk_bytes):
            actual_bytes += len(part)
            digest.update(part)
        actual_digest = digest.hexdigest()
    if actual_bytes != source_bytes or actual_digest != expected:
        raise AssertionError(
            f"payload integrity mismatch: bytes={actual_bytes}, expected={source_bytes}"
        )


def _worker(strategy: str, source_bytes: int, chunk_bytes: int, concurrency: int) -> dict:
    baseline = _rss_high_water_bytes()
    barrier = threading.Barrier(concurrency + 1)
    retained = []
    errors = []

    def build_one(stack: ExitStack):
        try:
            value = _build(strategy, source_bytes, chunk_bytes, stack)
            retained.append(value)
            barrier.wait(timeout=30)
            return value
        except BaseException as exc:
            errors.append(repr(exc))
            try:
                barrier.abort()
            except threading.BrokenBarrierError:
                pass
            raise

    started = time.perf_counter()
    with ExitStack() as stack:
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [pool.submit(build_one, stack) for _ in range(concurrency)]
            try:
                barrier.wait(timeout=30)
            except threading.BrokenBarrierError as exc:
                raise RuntimeError(
                    f"buffer builders did not reach the hold barrier: {errors}"
                ) from exc
            peak = _rss_high_water_bytes()
            rolled_count = 0
            disk_bytes = 0
            if strategy == "spooled":
                for value in retained:
                    if getattr(value, "_rolled", False):
                        rolled_count += 1
                        stat = os.fstat(value._file.fileno())
                        disk_bytes += stat.st_size
            for future in futures:
                _verify(strategy, future.result(), source_bytes, chunk_bytes)
            elapsed = time.perf_counter() - started

    return {
        "strategy": strategy,
        "source_bytes_per_request": source_bytes,
        "concurrency": concurrency,
        "rss_baseline_bytes": baseline,
        "rss_high_water_bytes": peak,
        "rss_high_water_delta_bytes": max(0, peak - baseline),
        "spooled_files_rolled": rolled_count,
        "temporary_file_bytes": disk_bytes,
        "elapsed_seconds": round(elapsed, 6),
        "integrity": "verified",
    }


def _run_parent(args) -> dict:
    rows = []
    for strategy in STRATEGIES:
        samples = []
        for repetition in range(args.repeats):
            command = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--worker", strategy,
                "--source-bytes", str(args.source_mib * MIB),
                "--chunk-bytes", str(args.chunk_kib * 1024),
                "--concurrency", str(args.concurrency),
                "--spool-threshold-bytes", str(args.spool_threshold_mib * MIB),
            ]
            completed = subprocess.run(command, check=True, capture_output=True, text=True)
            sample = json.loads(completed.stdout)
            sample["repetition"] = repetition + 1
            samples.append(sample)
        deltas = [sample["rss_high_water_delta_bytes"] for sample in samples]
        rows.append({
            "strategy": strategy,
            "samples": samples,
            "median_rss_delta_bytes": int(statistics.median(deltas)),
            "max_rss_delta_bytes": max(deltas),
        })
    return {
        "benchmark": "synthetic-upload-buffer-process-rss",
        "source_mib_per_request": args.source_mib,
        "chunk_kib": args.chunk_kib,
        "concurrency": args.concurrency,
        "spool_threshold_mib": args.spool_threshold_mib,
        "repeats": args.repeats,
        "measurement": "process VmHWM high-water delta; fresh interpreter per sample",
        "limitations": [
            "not an ASGI/server, parser, OCR, SQLite, or production-load measurement",
            "RSS includes interpreter and thread overhead; baseline subtraction is approximate",
            "spooled-file disk accounting uses the rolled temporary file size",
            "synthetic payload is repeated ASCII x bytes; no representative document corpus",
        ],
        "results": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-mib", type=int, default=10)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--spool-threshold-mib", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--worker", choices=STRATEGIES, help=argparse.SUPPRESS)
    parser.add_argument("--source-bytes", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--chunk-bytes", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--spool-threshold-bytes", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        global _WORKER_THRESHOLD
        _WORKER_THRESHOLD = args.spool_threshold_bytes
        if min(args.source_bytes, args.chunk_bytes, args.concurrency, _WORKER_THRESHOLD) < 1:
            parser.error("worker sizes and concurrency must be positive")
        if args.source_bytes * args.concurrency > 512 * MIB:
            parser.error("aggregate synthetic source bytes are limited to 512 MiB")
        print(json.dumps(
            _worker(args.worker, args.source_bytes, args.chunk_bytes, args.concurrency),
            sort_keys=True,
        ))
        return 0

    if min(
        args.source_mib, args.chunk_kib, args.concurrency,
        args.spool_threshold_mib, args.repeats,
    ) < 1:
        parser.error("sizes, concurrency, threshold, and repeats must be positive")
    if args.source_mib * args.concurrency > 512:
        parser.error("aggregate synthetic source bytes are limited to 512 MiB")
    print(json.dumps(_run_parent(args), indent=2, sort_keys=True))
    return 0


_WORKER_THRESHOLD = MIB


if __name__ == "__main__":
    raise SystemExit(main())
