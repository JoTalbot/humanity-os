# Upload-buffer process RSS benchmark

## Purpose

The existing upload-buffer probes use `tracemalloc` and explicit arithmetic. Those are useful for Python-managed allocations, but they do not measure process resident memory. This probe adds a separate process-level observation for the current request-body buffering shape and two alternatives.

It complements, rather than replaces, the admission-envelope model in `UPLOAD_ADMISSION_BEFORE_BODY.md` and the allocation comparison in `DOCUMENT_UPLOAD_BUFFER_MEMORY.md`.

## Run

```bash
python benchmarks/benchmark_upload_buffer_process_rss.py
python benchmarks/benchmark_upload_buffer_process_rss.py --source-mib 10 --concurrency 8 --repeats 5
```

Defaults: 10 MiB per request, 64 KiB chunks, four concurrent builders, 1 MiB spool threshold, and three fresh-process repetitions per strategy.

The benchmark compares:

- `list-join`: retain the chunk list and the joined immutable `bytes` payload, matching the current route's buffering shape.
- `bytearray`: retain one mutable byte buffer. This is not a drop-in replacement for the current bytes-only parser API.
- `spooled`: write to `SpooledTemporaryFile`, allowing data above the threshold to roll to a temporary file.

Each strategy/repetition runs in a fresh Python interpreter. Worker threads build their payloads and hold them concurrently at a barrier while the parent samples the process high-water RSS. Payload length and SHA-256 are checked before cleanup. The spooled case also reports the number of rolled files and their temporary-file sizes.

## Interpretation

The primary metric is the delta between the process high-water RSS before buffer construction and the high-water RSS while all concurrent payloads are retained. On Linux the probe reads `VmHWM` from `/proc/self/status`; otherwise it falls back to `resource.getrusage` with platform-specific units.

This is a process-level measurement, not a pure payload measurement. It includes interpreter, imported modules, thread stacks, allocator behavior, and benchmark overhead. Baseline subtraction is approximate because high-water RSS is monotonic within a process. Fresh interpreters isolate each sample; median and maximum deltas are reported to expose run-to-run spread.

## Evidence limits

- This does not run FastAPI, Starlette, an ASGI server, the actual upload route, bubblewrap, PDF/DOCX parsing, OCR, or SQLite persistence.
- The payload is synthetic repeated ASCII data, not a representative document corpus.
- The probe does not include kernel socket buffers, reverse-proxy buffers, page cache attribution, container/cgroup accounting, or child-process RSS.
- The thread concurrency is a controlled in-process buffer-retention scenario, not a multi-process deployment test.
- `SpooledTemporaryFile` behavior and temporary-file accounting are platform/filesystem dependent.
- Results must not be treated as production capacity, safe concurrency, or a reason to change production code.

## Research conclusion

The benchmark is intended to close one evidence gap: process RSS observations can differ from `tracemalloc` peaks because native allocations, allocator arenas, and thread/runtime overhead are not fully represented by Python allocation tracing. Compare the results with the existing tracemalloc probe, not instead of it.

A production decision still requires an ASGI-level test with bounded upload admission acquired before body consumption, slow-client/deadline behavior, cancellation, parser-worker admission held until worker completion, process-group cleanup, file-backed parser compatibility, aggregate temporary-disk quotas, and atomic source persistence. Multi-worker deployments also need an explicit global budget; a process-local semaphore is not a service-wide cap.

No production implementation change is proposed by this benchmark.


## Preliminary local smoke evidence

A separate equivalent Python harness was executed in fresh subprocesses (Python 3.13), with 2 MiB per request, 64 KiB chunks, concurrency 2, and a 1 MiB spool threshold. Length and SHA-256 checks passed for all three strategies.

| Strategy | Observed RSS high-water delta | Rolled files | Temporary file bytes |
|---|---:|---:|---:|
| list + join | 8.37 MiB | 0 | 0 |
| bytearray | 6.04 MiB | 0 | 0 |
| spooled | 3.35 MiB | 2 | 4 MiB |

These are single-sample smoke observations from the equivalent harness, not results from the checked-in CLI benchmark. They only show that the measurement concept and integrity checks work in this environment. Do not use them as stable comparative performance data or production capacity estimates. The checked-in script still requires exact-head CI and its own execution.
