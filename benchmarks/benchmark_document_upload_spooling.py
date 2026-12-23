"""Compare upload buffering strategies using synthetic Python heap measurements.

This is a research probe, not an ASGI, parser, or process-RSS benchmark.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from typing import Any

MIB = 1024 * 1024


def _expected_digest(source_bytes: int) -> str:
    block = b"x" * min(source_bytes, 1024 * 1024)
    digest = hashlib.sha256()
    remaining = source_bytes
    while remaining:
        part = block[: min(len(block), remaining)]
        digest.update(part)
        remaining -= len(part)
    return digest.hexdigest()


def list_then_join(source_bytes: int, chunk_bytes: int, threshold_bytes: int) -> dict[str, Any]:
    """Mirror the current list-of-chunks followed by a full bytes join."""
    del threshold_bytes
    chunks: list[bytes] = []
    for offset in range(0, source_bytes, chunk_bytes):
        chunks.append(b"x" * min(chunk_bytes, source_bytes - offset))
    payload = b"".join(chunks)
    digest = hashlib.sha256(payload).hexdigest()
    return {"bytes": len(payload), "sha256": digest, "spilled": False}


def bytearray_then_bytes(source_bytes: int, chunk_bytes: int, threshold_bytes: int) -> dict[str, Any]:
    """Compare a single growable in-memory buffer followed by bytes conversion."""
    del threshold_bytes
    payload = bytearray()
    for offset in range(0, source_bytes, chunk_bytes):
        payload.extend(b"x" * min(chunk_bytes, source_bytes - offset))
    final_bytes = bytes(payload)
    digest = hashlib.sha256(final_bytes).hexdigest()
    return {"bytes": len(final_bytes), "sha256": digest, "spilled": False}


def spooled_file(source_bytes: int, chunk_bytes: int, threshold_bytes: int) -> dict[str, Any]:
    """Write chunks to a bounded-memory SpooledTemporaryFile and hash on readback."""
    digest = hashlib.sha256()
    total = 0
    with tempfile.SpooledTemporaryFile(max_size=threshold_bytes, mode="w+b") as stream:
        for offset in range(0, source_bytes, chunk_bytes):
            part = b"x" * min(chunk_bytes, source_bytes - offset)
            stream.write(part)
        stream.seek(0)
        while True:
            part = stream.read(128 * 1024)
            if not part:
                break
            total += len(part)
            digest.update(part)
    return {
        "bytes": total,
        "sha256": digest.hexdigest(),
        "spilled": source_bytes > threshold_bytes,
    }


def measure(
    name: str,
    operation: Callable[[int, int, int], dict[str, Any]],
    source_bytes: int,
    chunk_bytes: int,
    threshold_bytes: int,
    expected_digest: str,
) -> dict[str, Any]:
    gc.collect()
    tracemalloc.start()
    started = time.perf_counter()
    result = operation(source_bytes, chunk_bytes, threshold_bytes)
    elapsed_ms = (time.perf_counter() - started) * 1000
    current_bytes, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    if result["bytes"] != source_bytes or result["sha256"] != expected_digest:
        raise AssertionError(f"{name}: content or digest mismatch")
    return {
        "strategy": name,
        "elapsed_ms": round(elapsed_ms, 2),
        "traced_peak_bytes": peak_bytes,
        "traced_peak_mib": round(peak_bytes / MIB, 3),
        "traced_current_bytes": current_bytes,
        "spilled_to_disk": result["spilled"],
        "verified_bytes": result["bytes"],
        "sha256": result["sha256"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-mib", type=int, default=10)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--spool-threshold-mib", type=int, default=1)
    args = parser.parse_args()
    if min(args.source_mib, args.chunk_kib, args.spool_threshold_mib) < 1:
        parser.error("source, chunk, and spool threshold values must be positive")

    source_bytes = args.source_mib * MIB
    chunk_bytes = args.chunk_kib * 1024
    threshold_bytes = args.spool_threshold_mib * MIB
    expected_digest = _expected_digest(source_bytes)
    strategies = [
        ("list+join (current route shape)", list_then_join),
        ("bytearray+bytes", bytearray_then_bytes),
        ("SpooledTemporaryFile", spooled_file),
    ]
    results = [
        measure(name, operation, source_bytes, chunk_bytes, threshold_bytes, expected_digest)
        for name, operation in strategies
    ]
    print(json.dumps({
        "method": "single-request synthetic comparison; tracemalloc + wall clock",
        "python_heap_only": True,
        "source_bytes": source_bytes,
        "chunk_bytes": chunk_bytes,
        "spool_threshold_bytes": threshold_bytes,
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
