"""Measure upload-time source retention and binary-source persistence amplification.

This is a synthetic memory envelope probe, not an ASGI or SQLite benchmark.
Run with: python benchmarks/benchmark_binary_source_memory.py --size-mib 10 --concurrency 2
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import resource
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor


def _rss_mib() -> float:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux reports KiB; macOS reports bytes.
    return value / (1024 * 1024) if sys.platform == "darwin" else value / 1024


def _hold_upload(size: int, extracted_chars: int, barrier: threading.Barrier) -> dict:
    source = b"x" * size
    digest = hashlib.sha256(source).hexdigest()
    encoded_bytes = base64.b64encode(source)
    encoded_text = encoded_bytes.decode("ascii")
    extracted_text = "p" * extracted_chars
    chunk_size = 1_200
    overlap = 150
    chunks = [
        extracted_text[start : start + chunk_size]
        for start in range(0, len(extracted_text), chunk_size - overlap)
    ]
    barrier.wait()
    return {
        "source": source,
        "encoded_text": encoded_text,
        "extracted_text": extracted_text,
        "chunks": chunks,
        "digest": digest,
        "encoded_bytes": encoded_bytes,
    }


def _worker(args: argparse.Namespace) -> int:
    baseline = _rss_mib()
    barrier = threading.Barrier(args.concurrency)
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [
            pool.submit(_hold_upload, args.size_mib * 1024 * 1024,
                        args.extracted_mib * 1024 * 1024, barrier)
            for _ in range(args.concurrency)
        ]
        retained = [future.result() for future in futures]
    peak = _rss_mib()
    expected = args.size_mib * 1024 * 1024
    valid = all(
        len(item["source"]) == expected
        and len(item["encoded_text"]) == ((expected + 2) // 3) * 4
        and hashlib.sha256(item["source"]).hexdigest() == item["digest"]
        for item in retained
    )
    print(json.dumps({
        "baseline_rss_mib": round(baseline, 2),
        "peak_rss_mib": round(peak, 2),
        "high_water_delta_mib": round(max(0.0, peak - baseline), 2),
        "uploads": args.concurrency,
        "source_mib_each": args.size_mib,
        "extracted_text_mib_each": args.extracted_mib,
        "encoded_source_chars_each": len(retained[0]["encoded_text"]),
        "chunk_count_each": len(retained[0]["chunks"]),
        "integrity": "PASS" if valid else "FAIL",
        "measurement": "process high-water RSS; approximate baseline subtraction",
    }, sort_keys=True))
    return 0 if valid else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, default=10)
    parser.add_argument("--extracted-mib", type=int, default=2)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.size_mib <= 10:
        parser.error("--size-mib must be between 1 and 10 (production source limit)")
    if not 1 <= args.extracted_mib <= 8:
        parser.error("--extracted-mib must be between 1 and 8 (worker output envelope)")
    if not 1 <= args.concurrency <= 32:
        parser.error("--concurrency must be between 1 and 32")
    if args.worker:
        return _worker(args)
    command = [sys.executable, __file__, "--worker",
               "--size-mib", str(args.size_mib),
               "--extracted-mib", str(args.extracted_mib),
               "--concurrency", str(args.concurrency)]
    completed = subprocess.run(command, check=False, capture_output=True, text=True)
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.stderr:
        print(completed.stderr, file=sys.stderr, end="")
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
