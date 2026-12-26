# Concurrent ASGI upload payload budget model

**Status: conservative arithmetic only. Not measured RSS/PSS, not a concurrency recommendation, and not a production capacity estimate.**

## Motivation

The single-upload model in `ASGI_UPLOAD_LIVE_REPRESENTATION_MODEL.md` estimates payload-only overlap for one request. Real request handlers can overlap: each request retains its stream chunks while assembling the joined body and creating Base64 representations. This extension answers a narrower planning question: what is the sum of those modeled per-request payload peaks if several uploads are simultaneously live?

## Model

For upload i with source size S_i and Base64 length B_i = 4 * ceil(S_i / 3), the existing source-derived model estimates:

- join phase: 2 * S_i;
- Base64 conversion phase: 2 * S_i + 2 * B_i;
- per-upload modeled peak: 2 * S_i + 2 * B_i.

For a set of concurrently live uploads, this tool sums each upload's own modeled peak:

`aggregate = Σ_i (2*S_i + 2*B_i)`

This is intentionally conservative with respect to phase alignment: it assumes every request may be charged its individual worst phase at once. It does not model request scheduling, phase skew, memory release timing, Python allocator reuse, or server buffering. For equal-size requests, the arithmetic scales linearly with concurrency.

Example: four simultaneous 10 MiB uploads produce a payload-only arithmetic budget of 195,734,208 bytes (~186.68 MiB). This is not process RSS and must not be presented as an expected production peak.

## Chunk-size caveat

Each modeled upload is restricted to the route's 10 MiB accepted-body limit. The route enforces a total request-body limit but no maximum individual ASGI stream-part size. The 64 KiB default only makes the reported chunk count conditional on an assumed maximum part size. It is not a Uvicorn, Starlette, transport, reverse-proxy, or application guarantee. The route receives each ASGI part before it can inspect that part's length, so a single part larger than 10 MiB may already be allocated before the route returns 413. Therefore 10 MiB is an accepted-body limit, not a strict pre-allocation bound; this model rejects sizes above the limit and does not bound transient memory for rejected oversized requests.

## What is excluded

Python object/list/allocator overhead; ASGI/Uvicorn and HTTP buffers; reverse-proxy/TLS buffering; parser and OCR process memory; decoded document structures; extracted text; SQLite bindings/page cache/WAL; request metadata; worker/process baselines; cgroup accounting; and other concurrent endpoints. The calculation does not establish that all listed requests are admitted by the application or deployment.

## Usage

```sh
python benchmarks/model_asgi_upload_concurrency_budget.py --bytes 10485760 10485760 10485760 10485760 --chunk-bytes 65536
```

Use heterogeneous sizes to model a workload mix. The script raises `TypeError` for non-sequence inputs, booleans, and other non-integer types; it raises `ValueError` for empty workloads, non-positive integers, and sizes above the route limit.

## Interpretation and next evidence gate

This model is useful for comparing workload scenarios and identifying the scale of payload representation alone. It cannot set a safe concurrency limit. That requires fresh-process experiments against the real route and parser/persistence path, representative payloads and chunking, multiple repetitions, process RSS/PSS plus cgroup memory, worker count, and a measured baseline. A production admission-control decision must also account for fairness, request cancellation/disconnect cleanup, timeouts, and temporary-disk limits if spooling is considered.

No production source or runtime behavior is changed by this research.

## Lifecycle audit clarification

A source-level follow-up is recorded in `ASGI_UPLOAD_MEMORY_LIFECYCLE_AUDIT.md`. The arithmetic above covers only selected parent-process payload representations. The real ingestion path additionally writes a temporary source file, starts a bubblewrap parser child that reads its own source bytes and builds parser structures, returns a bounded JSON response through a temporary output file, then Base64-encodes the parent-held source for SQLite persistence. These domains can overlap and are not included in the arithmetic sum. The worker's 768 MiB `RLIMIT_AS` is a per-worker virtual-address-space ceiling, not measured RSS/PSS or a concurrency budget. A production capacity conclusion requires separate-process server/client experiments that sample the server and parser-worker process tree plus cgroup and temporary-storage metrics.

