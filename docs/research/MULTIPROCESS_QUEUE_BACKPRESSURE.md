# Multiprocessing queue backpressure probe

## Purpose

This standalone probe exercises a failure mode relevant to benchmark harnesses: a child process sends a large result payload through a multiprocessing queue while the parent waits for child termination instead of draining the queue. Queue feeder threads can keep a child from exiting while the parent waits in `join()`, creating a circular wait once the pipe fills.

The probe uses the safer transport shape: producers emit bounded batches and the parent consumes concurrently. The queue itself has a small maximum size (two messages), so the run deliberately applies backpressure rather than relying on an unbounded queue.

## Reproduction

```bash
python benchmarks/probe_multiprocessing_queue_backpressure.py
python benchmarks/probe_multiprocessing_queue_backpressure.py --writers 4 --samples-per-writer 24000 --batch-size 128
```

The probe checks per-writer batch order, contiguous sample IDs, terminal sentinels, total sample count, producer exit codes, and a wall-clock timeout. It stores counters rather than retaining all samples in the parent.

## Interpretation and limits

- A PASS demonstrates that this bounded-batch + concurrent-drain protocol completed for the selected local process count and payload shape.
- It is not a formal proof that every queue usage is deadlock-free, nor a benchmark of HUMANITY OS application traffic.
- It does not test abrupt process death, OS resource exhaustion, queue corruption, or crash recovery.
- Throughput is a local synthetic measurement and must not be generalized into an application SLO.
- The correct lifecycle invariant is structural: start producers, drain their output while they can still be blocked on queue delivery, then join them; do not join producers before consuming potentially large queued payloads.
