"""Probe whole-body ASGI response retention while downstream send is blocked.

This stdlib-only model isolates the ASGI send boundary. It is not a Uvicorn,
socket, TLS, or production capacity benchmark.
Run: python benchmarks/probe_asgi_response_backpressure.py
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import tracemalloc


async def run_case(*, workers: int, payload_bytes: int) -> dict[str, object]:
    release = asyncio.Event()
    started = asyncio.Event()
    started_count = 0
    received: list[bytes] = []
    digests: list[str] = []
    baseline_current = 0

    async def worker(index: int) -> None:
        nonlocal started_count
        payload = bytes([index % 251]) * payload_bytes
        expected = hashlib.sha256(payload).hexdigest()
        # Mirrors the ASGI response contract: the complete body is one message.
        response_body = payload
        del payload

        async def send(message: dict[str, object]) -> None:
            nonlocal started_count
            if message.get("type") != "http.response.body":
                return
            body = message.get("body", b"")
            if not isinstance(body, bytes):
                raise AssertionError("ASGI body must be bytes")
            if len(body) != payload_bytes:
                raise AssertionError("response byte count changed")
            received.append(body)
            digest = hashlib.sha256(body).hexdigest()
            if digest != expected:
                raise AssertionError("response SHA-256 changed")
            digests.append(digest)
            started_count += 1
            if started_count == workers:
                started.set()
            await release.wait()

        # A response callable sends the complete body and awaits downstream send.
        await send({"type": "http.response.body", "body": response_body})

    tracemalloc.start()
    tasks = [asyncio.create_task(worker(index)) for index in range(workers)]
    await asyncio.wait_for(started.wait(), timeout=10)
    current, peak = tracemalloc.get_traced_memory()
    baseline_current = current
    retained_bytes = sum(len(body) for body in received)
    if retained_bytes != workers * payload_bytes:
        raise AssertionError("not all response bodies were retained at the send barrier")
    if len(set(digests)) != workers:
        raise AssertionError("unexpected duplicate payload digests")
    release.set()
    await asyncio.gather(*tasks)
    final_current, final_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "workers": workers,
        "payload_bytes_each": payload_bytes,
        "retained_response_body_bytes_at_blocked_send": retained_bytes,
        "tracemalloc_current_at_barrier": baseline_current,
        "tracemalloc_peak": max(peak, final_peak),
        "tracemalloc_current_after_release": final_current,
        "payload_sha256": digests,
        "all_tasks_completed": all(task.done() and not task.exception() for task in tasks),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--payload-mib", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.workers <= 32 or not 1 <= args.payload_mib <= 64:
        parser.error("workers must be 1..32 and payload-mib must be 1..64")
    result = asyncio.run(
        run_case(workers=args.workers, payload_bytes=args.payload_mib * 1024 * 1024)
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    if not result["all_tasks_completed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
