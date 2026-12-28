"""Probe bounded multiprocessing queue delivery and producer-failure detection.

Run the normal path:
    python benchmarks/probe_multiprocessing_failure_detection.py

Inject a producer exception and verify the parent detects it:
    python benchmarks/probe_multiprocessing_failure_detection.py --inject-failure
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import queue
import time
from typing import Any

_BATCH = "batch"
_DONE = "done"


def _produce(
    writer_id: int,
    samples: int,
    batch_size: int,
    output: Any,
    fail_after_batches: int | None,
) -> None:
    """Send bounded ordered batches; optionally fail before a selected batch."""
    batch_number = 0
    for start in range(0, samples, batch_size):
        if fail_after_batches is not None and batch_number >= fail_after_batches:
            raise RuntimeError("injected producer failure")
        stop = min(start + batch_size, samples)
        values = tuple(range(writer_id * samples + start, writer_id * samples + stop))
        output.put((_BATCH, writer_id, batch_number, values))
        batch_number += 1
    output.put((_DONE, writer_id, batch_number, ()))


def run_probe(
    writers: int,
    samples_per_writer: int,
    batch_size: int,
    timeout_seconds: float,
    fail_writer: int | None = None,
    fail_after_batches: int = 1,
) -> dict[str, int | float]:
    """Drain concurrently, detect missing terminal records, and always reap children."""
    if writers < 1 or samples_per_writer < 1 or batch_size < 1:
        raise ValueError("writers, samples_per_writer, and batch_size must be positive")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    if fail_writer is not None and not 0 <= fail_writer < writers:
        raise ValueError("fail_writer must identify an existing writer")
    if fail_after_batches < 0:
        raise ValueError("fail_after_batches must be non-negative")

    context = mp.get_context("spawn")
    output = context.Queue(maxsize=2)
    processes = [
        context.Process(
            target=_produce,
            args=(
                writer_id,
                samples_per_writer,
                batch_size,
                output,
                fail_after_batches if writer_id == fail_writer else None,
            ),
            name=f"queue-producer-{writer_id}",
        )
        for writer_id in range(writers)
    ]
    started = time.perf_counter()
    deadline = started + timeout_seconds
    completed: set[int] = set()
    next_batch = [0] * writers
    received_by_writer = [0] * writers
    received_batches = 0

    try:
        for process in processes:
            process.start()

        while len(completed) < writers:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for producer terminal records")
            try:
                kind, writer_id, batch_number, values = output.get(
                    timeout=min(0.05, remaining)
                )
            except queue.Empty:
                failed = [
                    (process.name, process.exitcode)
                    for process in processes
                    if process.exitcode is not None
                    and process.exitcode != 0
                    and int(process.name.rsplit("-", 1)[1]) not in completed
                ]
                if failed:
                    raise RuntimeError(f"producer exited without a terminal record: {failed}")
                exited_early = [
                    process.name
                    for process in processes
                    if process.exitcode == 0
                    and int(process.name.rsplit("-", 1)[1]) not in completed
                ]
                if exited_early:
                    raise RuntimeError(
                        f"producer exited successfully without a terminal record: {exited_early}"
                    )
                continue

            if kind not in (_BATCH, _DONE):
                raise AssertionError(f"unknown queue message kind: {kind!r}")
            if not isinstance(writer_id, int) or not 0 <= writer_id < writers:
                raise AssertionError(f"invalid writer ID: {writer_id!r}")
            if writer_id in completed:
                raise AssertionError(f"writer {writer_id} sent data after terminal record")

            if kind == _DONE:
                if values != () or batch_number != next_batch[writer_id]:
                    raise AssertionError(f"writer {writer_id} sent an invalid terminal record")
                if received_by_writer[writer_id] != samples_per_writer:
                    raise AssertionError(
                        f"writer {writer_id}: received {received_by_writer[writer_id]}, "
                        f"expected {samples_per_writer}"
                    )
                completed.add(writer_id)
                continue

            if batch_number != next_batch[writer_id]:
                raise AssertionError(
                    f"writer {writer_id}: expected batch {next_batch[writer_id]}, "
                    f"got {batch_number}"
                )
            if not values or len(values) > batch_size:
                raise AssertionError(f"invalid batch length: {len(values)}")
            expected_start = writer_id * samples_per_writer + received_by_writer[writer_id]
            if values != tuple(range(expected_start, expected_start + len(values))):
                raise AssertionError(f"writer {writer_id}: sample gap or duplication")
            received_by_writer[writer_id] += len(values)
            next_batch[writer_id] += 1
            received_batches += 1

        for process in processes:
            process.join(timeout=max(0.0, deadline - time.perf_counter()))
        alive = [process.name for process in processes if process.is_alive()]
        if alive:
            raise TimeoutError(f"producer processes did not exit: {alive}")
        failures = [(process.name, process.exitcode) for process in processes if process.exitcode]
        if failures:
            raise RuntimeError(f"producer exit failures: {failures}")

        total = sum(received_by_writer)
        expected = writers * samples_per_writer
        if total != expected:
            raise AssertionError(f"received {total} samples, expected {expected}")
        elapsed = time.perf_counter() - started
        return {
            "writers": writers,
            "samples_per_writer": samples_per_writer,
            "batch_size": batch_size,
            "queue_maxsize": 2,
            "batches_received": received_batches,
            "samples_received": total,
            "elapsed_seconds": elapsed,
            "samples_per_second": total / elapsed,
        }
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
        output.close()
        output.join_thread()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writers", type=int, default=2)
    parser.add_argument("--samples-per-writer", type=int, default=12000)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    parser.add_argument("--inject-failure", action="store_true")
    parser.add_argument("--fail-after-batches", type=int, default=1)
    args = parser.parse_args()

    try:
        result = run_probe(
            writers=args.writers,
            samples_per_writer=args.samples_per_writer,
            batch_size=args.batch_size,
            timeout_seconds=args.timeout_seconds,
            fail_writer=0 if args.inject_failure else None,
            fail_after_batches=args.fail_after_batches,
        )
    except RuntimeError as exc:
        if not args.inject_failure or "producer exited without a terminal record" not in str(exc):
            raise
        print(f"PASS: parent detected injected producer failure: {exc}")
        return 0

    if args.inject_failure:
        raise AssertionError("injected failure unexpectedly completed successfully")
    for key, value in result.items():
        print(f"{key}: {value}")
    print("PASS: bounded queue drained; all producers sent terminal records and exited cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
