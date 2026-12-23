# Research: aggregate upload-buffer RSS across worker processes

## Question

How does the upload-buffer memory envelope change when the same number of in-flight uploads is distributed across independent application worker processes?

This complements the single-process RSS and Python-heap probes. It does not replace an ASGI or production load test.

## Method

Run:

```sh
python benchmarks/benchmark_upload_multiworker_rss.py \
  --size-mib 8 --worker-processes 2 --concurrency-per-worker 2 \
  --spool-threshold-mib 1 --repeats 3
```

The Linux-only, standard-library probe starts independent Python processes with the `spawn` start method. Each process retains its configured number of synthetic upload buffers, then waits at a shared release event. The parent waits until every worker is holding its buffers and samples the sum of each child's `/proc/<pid>/status` `VmRSS`. It subtracts each child's pre-allocation RSS baseline. Per-child `VmHWM` deltas are also summed. **The sum of `VmRSS` is a process-accounting envelope, not unique physical memory:** shared file-backed pages can be counted once in each worker. It must not be interpreted as PSS/USS or service-wide unique RAM consumption. Every payload is checked for exact byte count and SHA-256 before the worker signals readiness.

Strategies:

1. `list-join`: retain the chunk list and joined immutable bytes, matching the current route's broad object-lifetime shape.
2. `bytearray-bytes`: grow a bytearray and convert it to the immutable bytes object expected by the current parser/store API.
3. `spooled`: write to `SpooledTemporaryFile` with a 1 MiB in-memory threshold; rolled files are retained until the parent releases the workers.

## Executed observation

Environment: Linux, Python 3.13.5; 2 worker processes; 2 in-flight uploads per worker; 4 total uploads; 8 MiB per upload; 64 KiB chunks; 1 MiB spool threshold; 3 fresh-process repetitions per strategy.

| Strategy | Median aggregate worker RSS delta | Maximum | Temporary disk | Integrity |
|---|---:|---:|---:|---|
| list + join | 64.04 MiB | 64.04 MiB | 0 | 4/4 per sample verified |
| bytearray + bytes | 48.23 MiB | 48.38 MiB | 0 | 4/4 per sample verified |
| spooled | 2.35 MiB | 2.51 MiB | 32 MiB | 4/4 per sample verified |

The same command completed all three repetitions for each strategy. `python -m py_compile benchmarks/benchmark_upload_multiworker_rss.py` passed. The results are exploratory samples, not stable capacity limits.

## Interpretation

- Worker count multiplies the baseline memory of the application process itself. A per-process concurrency limit is not a service-wide limit: total in-flight uploads can reach `worker_processes × concurrency_per_worker`.
- With four 8 MiB uploads retained across two processes, the list-plus-join shape added about 64 MiB of aggregate worker RSS in this synthetic probe, close to two payload copies per request.
- The bytearray strategy had a lower sampled RSS than list-plus-join, but still retained a full immutable bytes payload and showed a larger process high-water during conversion in exploratory runs. It is not equivalent to eliminating the parser's bytes input.
- Spooling sharply reduced measured worker RSS in this setup, but moved the 32 MiB payload to temporary storage. This is a resource trade, not resource elimination. A production design needs a hard aggregate disk quota and reliable cleanup.
- The aggregate source payload was 32 MiB, while the measured list-plus-join RSS delta was about 64 MiB. This is consistent with, but does not prove beyond this synthetic shape, the two-live-copy model.

## Limits

- No FastAPI/ASGI server, HTTP body streaming, real parser, bubblewrap, OCR, SQLite persistence, or application worker runtime was exercised.
- The parent process and kernel page cache are excluded. RSS is sampled while all children hold buffers; it is not a synchronized process-tree peak. Per-child high-water deltas are reported separately. Summed `VmRSS`/`VmHWM` can double-count shared pages across workers and is not PSS, USS, or unique physical memory. Use `smaps_rollup` PSS (or an equivalent process-tree accounting method) for physical-memory attribution.
- Repeated-byte payloads do not model real PDF/DOCX compression, extracted text, chunking, parser expansion, or SQLite base64 persistence.
- Spawned worker baseline includes Python interpreter/import overhead. Baseline subtraction is approximate and allocator behavior can retain freed pages.
- Temporary-file accounting is filesystem-specific; this probe does not model quotas, disk latency, inode exhaustion, cleanup after process kill, or shared-volume contention.
- No production concurrency recommendation or migration is made.

## Adoption gates

Before changing production upload handling, combine this process-level probe with the active ingress-admission, parser-admission, cancellation, and persistence research. Validate the real ASGI route with concurrent slow uploads, disconnects, parser completion after caller cancellation, multiple server workers, aggregate RSS, temporary-disk quotas, cleanup after worker termination, and SQLite/WAL headroom. Any semaphore or admission lease must be acquired before body buffering and have a service-wide scope or a documented worker-count-adjusted budget.

No production runtime, API, schema, tests, dependencies, auth/ACL, CI workflow, or deployment policy is changed by this research.
