"""Exercise bounded multiprocessing IPC when one producer exits unexpectedly.

Run with:
    python benchmarks/probe_multiprocessing_producer_failure.py
"""
from __future__ import annotations

import multiprocessing as mp
import queue
import time
from typing import Any

_SENTINEL = "DONE"


def _produce(
    writer_id: int,
    batches: int,
    output: Any,
    fail_after_batches: int | None,
) -> None:
    """Emit ordered batches; optionally fail with an uncaught worker exception."""
    for batch_number in range(batches):
        output.put((writer_id, batch_number, (writer_id, batch_number)))
        if fail_after_batches is not None and batch_number + 1 >= fail_after_batches:
            raise RuntimeError(f"injected producer failure: writer={writer_id}")
    output.put((writer_id, _SENTINEL, ()))


def run_failure_probe(
    writers: int = 2,
    batches_per_writer: int = 40,
    fail_writer: int = 0,
    fail_after_batches: int = 7,
    timeout_seconds: float = 10.0,
) -> dict[str, int | float | bool]:
    """Return evidence that a failed producer is detected without stranding peers."""
    if writers < 2:
        raise ValueError("writers must be >= 2 so a healthy peer can be observed")
    if not 0 <= fail_writer < writers:
        raise ValueError("fail_writer is outside the writer range")
    if not 1 <= fail_after_batches <= batches_per_writer:
        raise ValueError("fail_after_batches must be within the batch range")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")

    context = mp.get_context("spawn")
    output = context.Queue(maxsize=2)
    processes = [
        context.Process(
            target=_produce,
            args=(
                writer_id,
                batches_per_writer,
                output,
                fail_after_batches if writer_id == fail_writer else None,
            ),
            name=f"producer-{writer_id}",
        )
        for writer_id in range(writers)
    ]
    started = time.perf_counter()
    for process in processes:
        process.start()

    received = [0] * writers
    next_batch = [0] * writers
    sentinels: set[int] = set()
    deadline = started + timeout_seconds
    idle_after_exit = 0.0
    try:
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError("consumer did not reach a terminal state before deadline")
            try:
                writer_id, batch_number, payload = output.get(timeout=min(0.05, remaining))
                idle_after_exit = 0.0
            except queue.Empty:
                if all(not process.is_alive() for process in processes):
                    idle_after_exit += min(0.05, remaining)
                    # Process exit waits for its queue feeder to flush. A quiet period
                    # lets the parent observe all items flushed before worker exit.
                    if idle_after_exit >= 0.20:
                        break
                continue

            if not isinstance(writer_id, int) or not 0 <= writer_id < writers:
                raise AssertionError(f"invalid writer id: {writer_id!r}")
            if writer_id in sentinels:
                raise AssertionError(f"writer {writer_id} sent data after sentinel")
            if batch_number == _SENTINEL:
                if payload != ():
                    raise AssertionError("sentinel payload must be empty")
                if received[writer_id] != batches_per_writer:
                    raise AssertionError(f"writer {writer_id} sentinel arrived early")
                sentinels.add(writer_id)
                continue
            if batch_number != next_batch[writer_id]:
                raise AssertionError(
                    f"writer {writer_id}: expected batch {next_batch[writer_id]}, "
                    f"received {batch_number}"
                )
            if payload != (writer_id, batch_number):
                raise AssertionError("payload does not match its sequence envelope")
            received[writer_id] += 1
            next_batch[writer_id] += 1

        failures = {
            process.name: process.exitcode
            for process in processes
            if process.exitcode not in (0, None)
        }
        failed_process = processes[fail_writer]
        if failed_process.name not in failures:
            raise AssertionError(f"expected injected failure was not observed: {failures}")
        healthy = set(range(writers)) - {fail_writer}
        if not healthy.issubset(sentinels):
            raise AssertionError(f"healthy producers did not complete: {sentinels}")
        if fail_writer in sentinels:
            raise AssertionError("failed producer unexpectedly emitted a terminal sentinel")
        if received[fail_writer] != fail_after_batches:
            raise AssertionError(
                f"failed producer delivered {received[fail_writer]} batches; "
                f"expected {fail_after_batches}"
            )
        for writer_id in healthy:
            if received[writer_id] != batches_per_writer:
                raise AssertionError(f"healthy writer {writer_id} lost batches")

        elapsed = time.perf_counter() - started
        return {
            "writers": writers,
            "queue_maxsize": 2,
            "failed_writer": fail_writer,
            "failed_writer_exitcode": failed_process.exitcode or 0,
            "failed_writer_batches_received": received[fail_writer],
            "healthy_writers_completed": len(healthy),
            "healthy_batches_received": sum(received[i] for i in healthy),
            "nonzero_exit_observed": True,
            "failed_writer_sentinel_missing": fail_writer not in sentinels,
            "elapsed_seconds": elapsed,
        }
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
        # The parent only consumes; it never starts a feeder thread of its own.
        output.cancel_join_thread()
        output.close()


def main() -> int:
    result = run_failure_probe()
    for key, value in result.items():
        print(f"{key}: {value}")
    print("PASS: producer failure detected; healthy peer drained to its sentinel")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
