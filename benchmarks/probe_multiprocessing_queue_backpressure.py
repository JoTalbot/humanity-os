"""Probe bounded multiprocessing queue transport under producer backpressure.

Run with:
    python benchmarks/probe_multiprocessing_queue_backpressure.py
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import queue
import time
from typing import Any

_SENTINEL = "DONE"


def _produce(writer_id: int, samples: int, batch_size: int, output: Any) -> None:
    """Send deterministic sample IDs in bounded batches."""
    batch_number = 0
    for start in range(0, samples, batch_size):
        stop = min(start + batch_size, samples)
        values = tuple(range(writer_id * samples + start, writer_id * samples + stop))
        output.put((writer_id, batch_number, values))
        batch_number += 1
    output.put((writer_id, _SENTINEL, ()))


def run_probe(writers: int, samples_per_writer: int, batch_size: int, timeout: float) -> dict[str, int | float]:
    context = mp.get_context("spawn")
    output = context.Queue(maxsize=2)
    processes = [
        context.Process(
            target=_produce,
            args=(writer_id, samples_per_writer, batch_size, output),
            name=f"queue-producer-{writer_id}",
        )
        for writer_id in range(writers)
    ]
    started = time.perf_counter()
    for process in processes:
        process.start()

    completed: set[int] = set()
    next_batch = [0] * writers
    received_samples = 0
    received_batches = 0
    deadline = started + timeout
    try:
        while len(completed) < writers:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError("queue consumers did not receive all producer sentinels")
            try:
                writer_id, batch_number, values = output.get(timeout=min(0.2, remaining))
            except queue.Empty:
                failed = [p.name for p in processes if p.exitcode not in (None, 0)]
                if failed:
                    raise RuntimeError(f"producer process failed: {failed}")
                continue

            if not isinstance(writer_id, int) or not 0 <= writer_id < writers:
                raise AssertionError(f"invalid writer ID: {writer_id!r}")
            if writer_id in completed:
                raise AssertionError(f"writer {writer_id} sent data after its terminal sentinel")
            if batch_number == _SENTINEL:
                if values != () or received_samples < (writer_id + 1) * samples_per_writer:
                    # The aggregate check below is authoritative; this catches malformed sentinels.
                    if values != ():
                        raise AssertionError("terminal sentinel carried sample data")
                completed.add(writer_id)
                continue
            if batch_number != next_batch[writer_id]:
                raise AssertionError(
                    f"writer {writer_id}: expected batch {next_batch[writer_id]}, got {batch_number}"
                )
            if not values or len(values) > batch_size:
                raise AssertionError(f"invalid batch size: {len(values)}")
            expected_start = writer_id * samples_per_writer + received_by_writer[writer_id]
            if values != tuple(range(expected_start, expected_start + len(values))):
                raise AssertionError(f"writer {writer_id}: sample sequence gap or duplication")
            received_by_writer[writer_id] += len(values)
            next_batch[writer_id] += 1
            received_samples += len(values)
            received_batches += 1

        for process in processes:
            process.join(timeout=max(0.0, deadline - time.perf_counter()))
        alive = [process.name for process in processes if process.is_alive()]
        if alive:
            raise TimeoutError(f"producer processes did not exit: {alive}")
        failures = [(process.name, process.exitcode) for process in processes if process.exitcode != 0]
        if failures:
            raise RuntimeError(f"producer exit failures: {failures}")
        expected_total = writers * samples_per_writer
        if received_samples != expected_total:
            raise AssertionError(f"received {received_samples}, expected {expected_total}")
        elapsed = time.perf_counter() - started
        return {
            "writers": writers,
            "samples_per_writer": samples_per_writer,
            "batch_size": batch_size,
            "queue_maxsize": 2,
            "batches_received": received_batches,
            "samples_received": received_samples,
            "elapsed_seconds": elapsed,
            "samples_per_second": received_samples / elapsed,
        }
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
        output.close()
        output.join_thread()


# Parent-only accounting; initialized per probe invocation.
received_by_writer: list[int] = []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writers", type=int, default=2)
    parser.add_argument("--samples-per-writer", type=int, default=12_000)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    args = parser.parse_args()
    if args.writers < 1 or args.samples_per_writer < 1 or args.batch_size < 1:
        parser.error("writers, samples-per-writer, and batch-size must be positive")
    if args.timeout_seconds <= 0:
        parser.error("timeout-seconds must be positive")
    global received_by_writer
    received_by_writer = [0] * args.writers
    result = run_probe(args.writers, args.samples_per_writer, args.batch_size, args.timeout_seconds)
    for key, value in result.items():
        print(f"{key}: {value}")
    print("PASS: bounded queue drained concurrently; all producer samples arrived exactly once")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
