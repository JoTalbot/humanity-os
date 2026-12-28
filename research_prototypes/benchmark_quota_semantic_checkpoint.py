"""Benchmark genesis semantic checkpointing against paged suffix replay.

Run from the repository root:
    python research_prototypes/benchmark_quota_semantic_checkpoint.py \\
        --reservations 1000 10000 --page-sizes 100 1000 --repeats 3

The chain digests below are deterministic placeholders: this prototype does
not verify event hashes. A caller must authenticate each page and its final
digest independently before passing it to replay_semantic_suffix().
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
import tracemalloc
from collections.abc import Iterator
from itertools import islice

from research_prototypes.quota_semantic_checkpoint import (
    create_semantic_checkpoint,
    replay_semantic_suffix,
)

_STATES = ("held", "committed", "release_pending", "released")


def _events(reservations: int) -> Iterator[dict[str, object]]:
    """Stream a deterministic interleaved history with four events per ID."""
    sequence = 0
    for state in _STATES:
        for reservation in range(reservations):
            sequence += 1
            yield {
                "sequence": sequence,
                "reservation_id": f"reservation-{reservation:08d}",
                "idempotency_key": f"key-{reservation:08d}",
                "scope": f"tenant-{reservation % 17:02d}",
                "amount": 1 + reservation % 10_000,
                "state": state,
            }


def _digest(sequence: int) -> str:
    return hashlib.sha256(f"benchmark-prefix:{sequence}".encode("ascii")).hexdigest()


def _measure(callable_) -> tuple[float, int, object]:
    tracemalloc.start()
    started = time.perf_counter()
    result = callable_()
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return elapsed, peak, result


def _pages(events: Iterator[dict[str, object]], size: int) -> Iterator[list[dict[str, object]]]:
    while page := list(islice(events, size)):
        yield page


def benchmark(reservations: int, page_size: int, repeats: int) -> dict[str, object]:
    total = reservations * len(_STATES)
    genesis_seconds: list[float] = []
    genesis_peaks: list[int] = []
    paged_seconds: list[float] = []
    paged_peaks: list[int] = []

    for _ in range(repeats):
        elapsed, peak, genesis = _measure(
            lambda: create_semantic_checkpoint(
                _events(reservations), chain_digest=_digest(total)
            )
        )
        genesis_seconds.append(elapsed)
        genesis_peaks.append(peak)

        def replay_pages() -> dict[str, object]:
            event_stream = _events(reservations)
            prefix = list(islice(event_stream, page_size))
            checkpoint = create_semantic_checkpoint(
                prefix, chain_digest=_digest(len(prefix))
            )
            del prefix
            for page in _pages(event_stream, page_size):
                end_sequence = page[-1]["sequence"]
                checkpoint = replay_semantic_suffix(
                    checkpoint,
                    iter(page),
                    anchored_sequence=checkpoint["sequence"],
                    anchored_chain_digest=checkpoint["chain_digest"],
                    anchored_state_digest=checkpoint["state_digest"],
                    final_chain_digest=_digest(end_sequence),
                )
            return checkpoint

        elapsed, peak, replayed = _measure(replay_pages)
        paged_seconds.append(elapsed)
        paged_peaks.append(peak)
        if replayed != genesis:
            raise RuntimeError("paged replay differs from genesis checkpoint")

    genesis_best = min(genesis_seconds)
    paged_best = min(paged_seconds)
    return {
        "reservations": reservations,
        "events": total,
        "page_size": page_size,
        "repeats": repeats,
        "genesis_seconds_best": round(genesis_best, 6),
        "genesis_events_per_second": round(total / genesis_best, 1)
        if genesis_best
        else None,
        "genesis_peak_traced_bytes": max(genesis_peaks),
        "paged_replay_seconds_best": round(paged_best, 6),
        "paged_events_per_second": round(total / paged_best, 1)
        if paged_best
        else None,
        "paged_peak_traced_bytes": max(paged_peaks),
        "equivalent": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reservations", nargs="+", type=int, default=[100, 1000])
    parser.add_argument("--page-sizes", nargs="+", type=int, default=[10, 100, 1000])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if any(value < 1 for value in args.reservations + args.page_sizes):
        parser.error("reservation counts and page sizes must be positive")

    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "digest_note": "synthetic placeholders; no hash-chain verification",
                "memory_note": "tracemalloc includes streamed event generation and page buffers; excludes interpreter baseline and process RSS",
                "results": [
                    benchmark(count, page_size, args.repeats)
                    for count in args.reservations
                    for page_size in args.page_sizes
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
