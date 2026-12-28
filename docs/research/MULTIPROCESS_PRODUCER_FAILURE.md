# Multiprocessing producer failure probe

## Purpose

The existing bounded-queue probe establishes the normal-completion path: producers emit ordered batches and terminal sentinels, while the parent drains the queue before joining workers. It does not establish what happens when a producer exits with an uncaught exception.

This companion probe injects an application-level producer failure after a deterministic number of batches. A healthy peer continues to completion. The parent drains the same bounded queue, observes worker exit codes, validates per-writer ordering, and treats the failed worker's missing sentinel as an abnormal terminal state rather than waiting forever.

## Reproduction

```bash
python benchmarks/probe_multiprocessing_producer_failure.py
```

Defaults: multiprocessing `spawn`, two producers, queue `maxsize=2`, 40 batches per producer, and failure after batch 7 for writer 0. The expected failed worker exits non-zero; writer 1 delivers all 40 batches and its sentinel.

## Local execution evidence — 2026-12-23

Executed with Python 3.13 in the container:

| Writers | Queue maxsize | Failed writer | Batches before failure | Healthy batches | Exit observed | Elapsed |
|---:|---:|---:|---:|---:|---|---:|
| 2 | 2 | 0 | 7 | 40 | non-zero | 2.187 s |

The process exited successfully with the probe's PASS line. The worker's intentional uncaught `RuntimeError` produced the expected child-process traceback. This is a deterministic worker-exception test, not a SIGKILL, power-loss, queue-corruption, or kill-during-serialization test.

## Findings

- A producer's normal sentinel cannot be the only completion signal: a crashed producer cannot send it.
- The supervisor must combine queue messages with process liveness/exit-code observation and a bounded deadline.
- The healthy peer completed while the failed producer was classified separately; the consumer did not require a sentinel from the failed worker.
- Per-writer sequence checks expose gaps/reordering in the observed stream; they do not recover missing work.
- A non-zero worker exit must fail the overall job even when surviving workers complete successfully.

## Limits and next experiment

This probe covers an uncaught Python exception after a completed `Queue.put()`. It deliberately does not claim behavior for `Process.terminate()`, `os._exit()`, SIGKILL, OS resource exhaustion, or interruption while the queue feeder is serializing/writing a payload. Those cases may lose buffered messages or corrupt the shared queue and need an isolated follow-up experiment with an independent supervisor/control channel.

This is a standalone research artifact. It does not change production runtime, API/schema, auth/ACL/workspace policy, queue defaults, or CI workflows.
