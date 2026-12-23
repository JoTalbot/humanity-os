"""Compare synthetic binary-upload buffering strategies with tracemalloc.

This is a Python-heap microbenchmark, not an ASGI, disk-I/O, parser, or RSS test.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import tempfile
import tracemalloc
from contextlib import ExitStack
from typing import Any

MIB = 1024 * 1024


def _chunks(source_bytes: int, chunk_bytes: int):
    for offset in range(0, source_bytes, chunk_bytes):
        yield b"x" * min(chunk_bytes, source_bytes - offset)


def _build_list_join(source_bytes: int, chunk_bytes: int, stack: ExitStack) -> Any:
    body = list(_chunks(source_bytes, chunk_bytes))
    return body, b"".join(body)


def _build_bytearray(source_bytes: int, chunk_bytes: int, stack: ExitStack) -> Any:
    payload = bytearray()
    for part in _chunks(source_bytes, chunk_bytes):
        payload.extend(part)
    return payload


def _build_bytearray_bytes(source_bytes: int, chunk_bytes: int, stack: ExitStack) -> Any:
    payload = _build_bytearray(source_bytes, chunk_bytes, stack)
    # This final copy is required by the current parse_document_isolated(bytes) API.
    return payload, bytes(payload)


def _build_spooled(source_bytes: int, chunk_bytes: int, stack: ExitStack) -> Any:
    payload = stack.enter_context(
        tempfile.SpooledTemporaryFile(max_size=MIB, mode="w+b")
    )
    for part in _chunks(source_bytes, chunk_bytes):
        payload.write(part)
    payload.seek(0)
    return payload


def _verify(value: Any, source_bytes: int, chunk_bytes: int, expected_hash: str) -> None:
    if isinstance(value, tuple):
        retained, payload = value
        if isinstance(retained, list):
            if sum(map(len, retained)) != source_bytes:
                raise AssertionError("chunk list length mismatch")
        elif len(retained) != source_bytes:
            raise AssertionError("bytearray length mismatch")
        if len(payload) != source_bytes or hashlib.sha256(payload).hexdigest() != expected_hash:
            raise AssertionError("materialized payload hash mismatch")
        return

    if isinstance(value, bytearray):
        if len(value) != source_bytes or hashlib.sha256(value).hexdigest() != expected_hash:
            raise AssertionError("bytearray hash mismatch")
        return

    value.seek(0, 2)
    if value.tell() != source_bytes:
        raise AssertionError("spooled file length mismatch")
    value.seek(0)
    digest = hashlib.sha256()
    while block := value.read(chunk_bytes):
        digest.update(block)
    if digest.hexdigest() != expected_hash:
        raise AssertionError("spooled file hash mismatch")


def measure(
    name: str, builder, concurrency: int, source_bytes: int, chunk_bytes: int
) -> dict[str, int | float | str]:
    gc.collect()
    expected_hash = hashlib.sha256(b"x" * source_bytes).hexdigest()
    with ExitStack() as stack:
        tracemalloc.start()
        retained = [
            builder(source_bytes, chunk_bytes, stack) for _ in range(concurrency)
        ]
        current, peak = tracemalloc.get_traced_memory()
        for value in retained:
            _verify(value, source_bytes, chunk_bytes, expected_hash)
        tracemalloc.stop()

    source_total = concurrency * source_bytes
    return {
        "strategy": name,
        "concurrent_requests": concurrency,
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
        levels = [int(item) for item in args.concurrency.split(",")]
    except ValueError:
        parser.error("concurrency must be comma-separated integers")
    if not levels or any(level < 1 for level in levels):
        parser.error("concurrency levels must be positive")

    source_bytes = args.source_mib * MIB
    chunk_bytes = args.chunk_kib * 1024
    strategies = (
        ("list_plus_join", _build_list_join),
        ("bytearray_buffer_only", _build_bytearray),
        ("bytearray_plus_required_bytes_copy", _build_bytearray_bytes),
        ("spooled_file_1m_threshold", _build_spooled),
    )
    results = [
        measure(name, builder, level, source_bytes, chunk_bytes)
        for level in levels
        for name, builder in strategies
    ]
    print(json.dumps({
        "method": "tracemalloc; retained payloads; SHA-256 verified",
        "python_heap_only": True,
        "spooled_file_threshold_bytes": MIB,
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
