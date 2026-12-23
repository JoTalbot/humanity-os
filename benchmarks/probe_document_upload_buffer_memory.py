"""Measure Python heap retained by the current binary-upload buffering shape.

This is a synthetic memory probe, not an ASGI or parser benchmark.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import tracemalloc


MIB = 1024 * 1024


def collect_like_upload_route(source_bytes: int, chunk_bytes: int) -> tuple[list[bytes], bytes]:
    """Mirror app.py's body-list accumulation followed by bytes.join()."""
    body: list[bytes] = []
    total = 0
    for offset in range(0, source_bytes, chunk_bytes):
        part = b"x" * min(chunk_bytes, source_bytes - offset)
        total += len(part)
        body.append(part)
    if total != source_bytes:
        raise AssertionError("synthetic upload length mismatch")
    return body, b"".join(body)


def measure(concurrency: int, source_bytes: int, chunk_bytes: int) -> dict[str, int | float]:
    gc.collect()
    tracemalloc.start()
    retained: list[tuple[list[bytes], bytes]] = []
    for _ in range(concurrency):
        retained.append(collect_like_upload_route(source_bytes, chunk_bytes))
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    expected_hash = hashlib.sha256(b"x" * source_bytes).hexdigest()
    for body, payload in retained:
        if len(payload) != source_bytes or hashlib.sha256(payload).hexdigest() != expected_hash:
            raise AssertionError("buffered payload differs from the source")
        if sum(map(len, body)) != source_bytes:
            raise AssertionError("chunk list does not match the source length")

    source_total = concurrency * source_bytes
    return {
        "concurrent_requests": concurrency,
        "source_bytes_per_request": source_bytes,
        "source_bytes_total": source_total,
        "traced_current_bytes": current,
        "traced_peak_bytes": peak,
        "peak_to_source_ratio": round(peak / source_total, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-mib", type=int, default=10)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--concurrency", default="1,2,4,8")
    args = parser.parse_args()
    if args.source_mib < 1 or args.chunk_kib < 1:
        parser.error("source and chunk sizes must be positive")
    try:
        levels = [int(value) for value in args.concurrency.split(",")]
    except ValueError:
        parser.error("concurrency must be a comma-separated list of integers")
    if not levels or any(value < 1 for value in levels):
        parser.error("concurrency levels must be positive")

    source_bytes = args.source_mib * MIB
    chunk_bytes = args.chunk_kib * 1024
    results = [measure(level, source_bytes, chunk_bytes) for level in levels]
    print(json.dumps({
        "method": "tracemalloc; body list retained alongside joined bytes",
        "python_heap_only": True,
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
