"""Reproducible CPU and allocation benchmark for quota event-chain helpers.

Run from the repository root:
    python research_prototypes/benchmark_quota_event_chain.py --sizes 1000 10000 100000

Results are diagnostic only; compare on the same interpreter and host.
"""
from __future__ import annotations

import argparse
import json
import time
import tracemalloc
from collections.abc import Iterator

from research_prototypes.quota_event_chain import build_chain, verify_chain


def _events(count: int) -> Iterator[dict[str, object]]:
    for sequence in range(1, count + 1):
        yield {
            "sequence": sequence,
            "reservation_id": f"reservation-{sequence // 4}",
            "idempotency_key": f"key-{sequence // 4}",
            "scope": "global",
            "amount": 1 + sequence % 7,
            "state": ("held", "committed", "release_pending", "released")[
                (sequence - 1) % 4
            ],
        }


def _measure(callable_, repeats: int) -> tuple[float, int, object]:
    durations: list[float] = []
    peak_bytes = 0
    result = None
    for _ in range(repeats):
        tracemalloc.start()
        started = time.perf_counter()
        result = callable_()
        durations.append(time.perf_counter() - started)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_bytes = max(peak_bytes, peak)
    return min(durations), peak_bytes, result


def benchmark(size: int, repeats: int) -> dict[str, object]:
    build_seconds, build_peak, records = _measure(
        lambda: build_chain(_events(size)), repeats
    )
    verify_seconds, verify_peak, verified = _measure(
        lambda: verify_chain(iter(records)), repeats
    )
    if verified != (size, records[-1]["digest"] if records else "0" * 64):
        raise RuntimeError("benchmark verification returned an unexpected anchor")
    return {
        "events": size,
        "repeats": repeats,
        "build_seconds_best": round(build_seconds, 6),
        "build_events_per_second": round(size / build_seconds, 1)
        if build_seconds
        else None,
        "build_peak_traced_bytes": build_peak,
        "verify_seconds_best": round(verify_seconds, 6),
        "verify_events_per_second": round(size / verify_seconds, 1)
        if verify_seconds
        else None,
        "verify_peak_traced_bytes": verify_peak,
        "record_count": len(records),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if any(size < 1 for size in args.sizes):
        parser.error("all sizes must be positive")
    print(
        json.dumps(
            {
                "python": __import__("platform").python_version(),
                "results": [benchmark(size, args.repeats) for size in args.sizes],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
