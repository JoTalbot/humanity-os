# Multiprocessing queue backpressure probe

## Purpose

This standalone probe exercises a lifecycle hazard relevant to research and benchmark harnesses: a child process can remain alive while its multiprocessing queue feeder thread is blocked delivering a large payload. If the parent waits in join() before draining the queue, both sides can wait indefinitely once the pipe fills.

The safer protocol is to start producers, drain bounded batches concurrently, observe one terminal sentinel per producer, and only then join producers. The queue has maxsize=2, deliberately applying backpressure.

## Reproduction

```bash
python benchmarks/probe_multiprocessing_queue_backpressure.py
python benchmarks/probe_multiprocessing_queue_backpressure.py --writers 4 --samples-per-writer 24000 --batch-size 128
python benchmarks/probe_multiprocessing_queue_backpressure.py --writers 8 --samples-per-writer 5000 --batch-size 32
```

The probe checks per-writer batch order, contiguous sample IDs, terminal sentinels, total sample count, producer exit codes, and a wall-clock timeout. The parent stores counters rather than retaining the complete sample stream.

## Local execution evidence — 2026-12-23

The probe source was copied from the Agent 5 research branch and executed locally with Python's spawn multiprocessing context. Three parameter sets completed successfully:

| Writers | Samples / writer | Batch size | Queue maxsize | Batches | Samples | Elapsed (s) | Samples/s |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 12,000 | 128 | 2 | 188 | 24,000 | 1.459 | 16,452 |
| 4 | 24,000 | 128 | 2 | 752 | 96,000 | 2.894 | 33,174 |
| 8 | 5,000 | 32 | 2 | 1,256 | 40,000 | 5.553 | 7,204 |

All three runs received every sample exactly once, preserved per-writer ordering, received terminal sentinels, and observed clean producer exits.

These are isolated synthetic measurements from one environment, not repeatable performance claims or HUMANITY OS application benchmarks. The parameter sets differ in batch size and samples per writer, so their throughput figures must not be compared as a controlled scaling curve. No repository-wide pytest, Ruff, package build, or GitHub Actions CI result is claimed by this local probe execution.

## Interpretation and limits

- A PASS demonstrates completion for the selected local process count and payload shape; it is not a formal proof of deadlock freedom.
- The probe does not test abrupt process death, OS resource exhaustion, queue corruption, or crash recovery.
- Throughput is a local synthetic measurement and must not be generalized into an application SLO.
- The lifecycle invariant is structural: drain output while producers may still be blocked on queue delivery; do not join producers before consuming potentially large queued payloads.