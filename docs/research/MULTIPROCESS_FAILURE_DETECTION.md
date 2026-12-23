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
