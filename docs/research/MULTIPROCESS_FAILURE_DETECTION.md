# Multiprocessing producer failure detection

## Question

A bounded multiprocessing queue can avoid the classic feeder-thread deadlock only if the parent drains while producers are active. A separate failure mode remains: a producer can exit without its terminal record. The parent must distinguish this from a slow producer and must not wait for the global timeout when the child has already exited.

## Protocol

- Queue messages are typed as `batch` or `done`; a terminal record includes the next expected batch number.
- The parent drains the bounded queue continuously and validates per-writer batch order and sample continuity.
- On `queue.Empty`, the parent checks child exit codes. A child that has exited but has not delivered its terminal record is a failure, not successful completion.
- The parent joins only after all terminal records have arrived.
- The `finally` block terminates and reaps any remaining children, then closes the queue.

## Reproduction

```bash
python benchmarks/probe_multiprocessing_failure_detection.py
python benchmarks/probe_multiprocessing_failure_detection.py --inject-failure
python benchmarks/probe_multiprocessing_failure_detection.py --inject-failure --fail-after-batches 0
```

The injected path raises inside writer 0 after a configurable number of batches. The expected CLI result is a PASS only when the parent reports the missing terminal record and cleans up the remaining processes.

## Evidence boundary

This is a standalone Python multiprocessing protocol probe using `spawn` and a local bounded queue. It does not exercise HUMANITY OS runtime IPC, SQLite, production workers, process supervisors, OS resource exhaustion, queue corruption, or machine-level crash recovery. A passing run demonstrates the selected cases only; it is not a formal proof of deadlock freedom.

## Local execution evidence — 2026-12-23

A source-equivalent copy of the committed protocol was executed on Python 3.13.5/Linux with the `spawn` context:

| Scenario | Result |
|---|---|
| 2 writers × 12,000 samples, batch 128, queue maxsize 2 | PASS; 24,000 samples, 188 batches, 2.139 s (~11,223 samples/s) |
| Inject writer-0 exception after one batch | PASS; parent detected non-zero child exit without terminal record and returned promptly |
| Inject writer-0 exception before first batch | PASS; parent detected missing terminal record and cleaned up |
| 4 writers × 24,000 samples, batch 128 | PASS; 96,000 samples, 752 batches, 3.389 s (~28,329 samples/s) |

The injected worker traceback is expected evidence of the deliberate exception. All CLI subprocesses exited with status 0, including both expected-failure cases. These timings are local smoke observations, not a controlled throughput comparison. The exact committed file has not yet been run from a repository checkout; repository pytest, Ruff, package build, and exact-head Actions CI are not claimed.
