"""Compare buffered upload retention with a file-backed ingress handoff.

Research-only synthetic probe. It does not run FastAPI, bubblewrap, SQLite, or a
real document parser; see docs/research/FILE_BACKED_INGESTION_ENVELOPE.md.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import hashlib
import json
import os
import resource
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from pathlib import Path


def _rss_mib() -> float:
    # Linux reports ru_maxrss in KiB.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for part in iter(lambda: source.read(64 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def _worker(strategy: str, size_mib: int, concurrency: int, chunk_kib: int) -> dict:
    size = size_mib * 1024 * 1024
    chunk_size = chunk_kib * 1024
    root = Path(tempfile.mkdtemp(prefix="humanity-os-file-ingest-"))
    barrier = threading.Barrier(concurrency + 1)
    release = threading.Event()
    errors: list[str] = []
    results: list[dict] = []
    tracemalloc.start()
    rss_before = _rss_mib()

    def one(index: int) -> None:
        path = root / f"source-{index}.bin"
        expected = hashlib.sha256()
        if strategy == "buffered-list-join":
            pieces = []
            remaining = size
            seed = bytes([index + 1])
            while remaining:
                part = seed * min(chunk_size, remaining)
                pieces.append(part)
                expected.update(part)
                remaining -= len(part)
            data = b"".join(pieces)
            with path.open("wb") as target:
                target.write(data)
                target.flush()
            parser_digest = _sha256_file(path)
            encoded = base64.b64encode(data).decode("ascii")
            # Keep both the original chunk list and joined bytes alive until
            # all concurrent workers have reached the measurement barrier.
            retained = (pieces, data, encoded)
        elif strategy == "file-backed":
            seed = bytes([index + 1])
            with path.open("wb") as target:
                remaining = size
                while remaining:
                    part = seed * min(chunk_size, remaining)
                    target.write(part)
                    expected.update(part)
                    remaining -= len(part)
                target.flush()
            # This models a parser receiving the upload path directly, then
            # the existing TEXT/base64 persistence contract materializing one
            # full source read. It intentionally does not claim streaming DB IO.
            parser_digest = _sha256_file(path)
            data_for_persistence = path.read_bytes()
            encoded = base64.b64encode(data_for_persistence).decode("ascii")
            retained = (data_for_persistence, encoded)
        else:
            raise ValueError(f"unknown strategy: {strategy}")

        digest = expected.hexdigest()
        source_value = data if strategy == "buffered-list-join" else data_for_persistence
        if len(source_value) != size or hashlib.sha256(source_value).hexdigest() != digest:
            errors.append(f"worker {index}: source digest mismatch")
        if parser_digest != digest:
            errors.append(f"worker {index}: parser-path digest mismatch")
        if len(encoded) != ((size + 2) // 3) * 4:
            errors.append(f"worker {index}: base64 length mismatch")
        results.append({"bytes": size, "sha256": digest})
        barrier.wait(timeout=30)
        release.wait(timeout=30)
        # Keep allocations live until after the sampled peak.
        if not retained:
            errors.append(f"worker {index}: retained buffers unexpectedly empty")

    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(one, index) for index in range(concurrency)]
        barrier.wait(timeout=60)
        current, peak = tracemalloc.get_traced_memory()
        temp_bytes = sum(p.stat().st_size for p in root.glob("*.bin"))
        rss_peak = _rss_mib()
        release.set()
        for future in futures:
            future.result()
    elapsed_ms = (time.perf_counter() - started) * 1000
    tracemalloc.stop()
    for path in root.glob("*"):
        path.unlink()
    root.rmdir()
    if errors:
        raise RuntimeError("; ".join(errors))
    return {
        "strategy": strategy,
        "size_mib_per_upload": size_mib,
        "concurrency": concurrency,
        "chunk_kib": chunk_kib,
        "tracemalloc_current_mib_at_barrier": round(current / 1024 / 1024, 2),
        "tracemalloc_peak_mib": round(peak / 1024 / 1024, 2),
        "rss_peak_delta_mib": round(max(0.0, rss_peak - rss_before), 2),
        "temporary_source_bytes_at_barrier": temp_bytes,
        "elapsed_ms": round(elapsed_ms, 2),
        "integrity_checks": len(results) * 3,
    }


def _run_child(strategy: str, size_mib: int, concurrency: int, chunk_kib: int) -> dict:
    command = [
        sys.executable, str(Path(__file__).resolve()), "--worker",
        strategy, str(size_mib), str(concurrency), str(chunk_kib),
    ]
    completed = subprocess.run(command, check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--worker", nargs=4, metavar=("STRATEGY", "SIZE", "CONCURRENCY", "CHUNK"))
    args = parser.parse_args()
    if args.worker:
        strategy, size, concurrency, chunk = args.worker
        print(json.dumps(_worker(strategy, int(size), int(concurrency), int(chunk))))
        return
    if min(args.size_mib, args.concurrency, args.chunk_kib) < 1:
        parser.error("size, concurrency, and chunk size must be positive")
    rows = [
        _run_child(strategy, args.size_mib, args.concurrency, args.chunk_kib)
        for strategy in ("buffered-list-join", "file-backed")
    ]
    print(json.dumps({"python": sys.version.split()[0], "results": rows}, indent=2))


if __name__ == "__main__":
    main()
