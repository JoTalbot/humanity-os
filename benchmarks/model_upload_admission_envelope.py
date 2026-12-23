#!/usr/bin/env python3
"""Model upload-buffer memory envelopes for admission before vs after body reads.

This is arithmetic over explicit assumptions, not an ASGI/RSS benchmark.
"""
from __future__ import annotations

import argparse
import json

MIB = 1024 * 1024


def envelope(
    *,
    max_source_bytes: int,
    concurrent_requests: int,
    upload_slots: int,
    spool_threshold_bytes: int,
) -> dict[str, int | str]:
    if min(max_source_bytes, concurrent_requests, upload_slots, spool_threshold_bytes) < 1:
        raise ValueError("all sizes and concurrency values must be positive")

    # Current route retains chunk bytes and creates a joined immutable bytes
    # object before entering DocumentStore.create_binary. Approximate payload
    # peak as two full copies; Python object overhead and server buffers excluded.
    current_body_peak = 2 * max_source_bytes
    unbounded_pre_parser_gate = concurrent_requests * current_body_peak
    admitted_body_peak = min(concurrent_requests, upload_slots) * current_body_peak
    admitted_uploads = min(concurrent_requests, upload_slots)
    spooled_heap_peak = admitted_uploads * min(spool_threshold_bytes, max_source_bytes)
    spooled_disk_peak = admitted_uploads * max_source_bytes

    return {
        "scenario": "upload-admission-before-body",
        "max_source_mib": max_source_bytes // MIB,
        "concurrent_requests": concurrent_requests,
        "upload_slots": upload_slots,
        "current_list_join_approx_mib_per_request": current_body_peak // MIB,
        "parser_gate_after_body_approx_payload_mib": unbounded_pre_parser_gate // MIB,
        "upload_gate_before_body_approx_payload_mib": admitted_body_peak // MIB,
        "spooled_before_body_python_heap_mib": spooled_heap_peak // MIB,
        "spooled_before_body_temp_disk_mib": spooled_disk_peak // MIB,
        "excluded": "Python object overhead, ASGI/proxy/kernel buffers, parser memory, SQLite, other endpoints",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-source-mib", type=int, default=10)
    parser.add_argument("--concurrent-requests", type=int, default=16)
    parser.add_argument("--upload-slots", type=int, default=2)
    parser.add_argument("--spool-threshold-mib", type=int, default=1)
    args = parser.parse_args()
    if min(args.max_source_mib, args.concurrent_requests, args.upload_slots, args.spool_threshold_mib) < 1:
        parser.error("all arguments must be positive")
    result = envelope(
        max_source_bytes=args.max_source_mib * MIB,
        concurrent_requests=args.concurrent_requests,
        upload_slots=args.upload_slots,
        spool_threshold_bytes=args.spool_threshold_mib * MIB,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
