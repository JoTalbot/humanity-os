#!/usr/bin/env python3
"""Synthetic ASGI-boundary comparison of whole-body and chunked response ownership.

This deliberately models application-owned payload objects, not server/socket RSS.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import statistics
import time
from collections.abc import AsyncIterator


def payload_chunk(index: int, size: int) -> bytes:
    seed = hashlib.sha256(f"humanity-os-stream-probe:{index}".encode()).digest()
    repeats = (size + len(seed) - 1) // len(seed)
    return (seed * repeats)[:size]


async def whole_body(size: int, chunk_size: int) -> AsyncIterator[bytes]:
    # Deliberately materialize the complete body before the first ASGI send.
    parts = [payload_chunk(i, min(chunk_size, size - i * chunk_size))
             for i in range((size + chunk_size - 1) // chunk_size)]
    body = b"".join(parts)
    del parts
    yield body


async def chunked_body(size: int, chunk_size: int) -> AsyncIterator[bytes]:
    # Generate each chunk only when the consumer requests the next one.
    for offset in range(0, size, chunk_size):
        yield payload_chunk(offset // chunk_size, min(chunk_size, size - offset))


async def run_case(mode: str, concurrency: int, size: int, chunk_size: int) -> dict[str, object]:
    entered = asyncio.Event()
    release = asyncio.Event()
    waiting = 0
    arrived = 0
    retained_at_barrier = 0
    peak_retained = 0
    completed = 0
    digests: list[str] = []
    lengths: list[int] = []

    async def worker(worker_id: int) -> None:
        nonlocal waiting, arrived, retained_at_barrier, peak_retained, completed
        source = whole_body(size, chunk_size) if mode == "whole" else chunked_body(size, chunk_size)
        digest = hashlib.sha256()
        length = 0
        async for chunk in source:
            length += len(chunk)
            digest.update(chunk)
            # This counter is the payload currently passed to a blocked send.
            waiting += len(chunk)
            peak_retained = max(peak_retained, waiting)
            if not entered.is_set():
                retained_at_barrier += len(chunk)
                arrived += 1
                if arrived == concurrency:
                    entered.set()
            await release.wait()
            waiting -= len(chunk)
        digests.append(digest.hexdigest())
        lengths.append(length)
        completed += 1

    tasks = [asyncio.create_task(worker(i)) for i in range(concurrency)]
    await asyncio.wait_for(entered.wait(), timeout=10)
    barrier_bytes = retained_at_barrier
    release.set()
    await asyncio.gather(*tasks)

    expected_digest = hashlib.sha256(
        b"".join(payload_chunk(i, min(chunk_size, size - i * chunk_size))
                 for i in range((size + chunk_size - 1) // chunk_size))
    ).hexdigest()
    assert completed == concurrency
    assert lengths == [size] * concurrency
    assert digests == [expected_digest] * concurrency
    return {
        "mode": mode,
        "concurrency": concurrency,
        "body_bytes_each": size,
        "chunk_bytes": chunk_size,
        "payload_bytes_at_first_blocked_send_barrier": barrier_bytes,
        "theoretical_whole_body_bytes": concurrency * size,
        "peak_simultaneously_passed_to_send_bytes": peak_retained,
        "completed": completed,
        "integrity": "PASS",
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--size-mib", type=int, default=4)
    parser.add_argument("--chunk-kib", type=int, default=64)
    args = parser.parse_args()
    if min(args.concurrency, args.size_mib, args.chunk_kib) <= 0:
        parser.error("all numeric arguments must be positive")
    size = args.size_mib * 1024 * 1024
    chunk = args.chunk_kib * 1024

    results = []
    for mode in ("whole", "stream"):
        started = time.perf_counter()
        result = await run_case(mode, args.concurrency, size, chunk)
        result["elapsed_seconds"] = round(time.perf_counter() - started, 6)
        results.append(result)
    print(json.dumps({
        "environment": {"python": __import__("sys").version.split()[0]},
        "results": results,
        "interpretation": (
            "Synthetic ownership accounting only. The blocked-send counter measures bytes "
            "passed to the modeled ASGI send call; it is not RSS/PSS or proof of server, "
            "kernel, TLS, proxy, or socket buffering behavior."
        ),
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
