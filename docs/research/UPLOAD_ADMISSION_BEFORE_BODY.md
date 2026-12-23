# Research: acquire upload capacity before consuming request bodies

## Finding

The current `POST /v1/documents/file` route in `src/humanity_os/app.py` iterates `request.stream()`, retains each chunk in a `list[bytes]`, and only after the stream completes calls `documents.create_binary(filename, b"".join(body), ...)`. The parser limit is `MAX_SOURCE_BYTES = 10 * 1024 * 1024` in `src/humanity_os/document_parsers.py`.

The `b"".join(body)` expression creates a complete immutable payload while the original chunk list remains live in the route frame. For a maximum-size request, the payload bytes alone can therefore approach two copies (about 20 MiB), excluding chunk/object overhead. This is not a measured RSS figure; it is a direct consequence of the current object lifetimes.

A parser-admission gate acquired only when `documents.create_binary` starts is too late to bound upload-body memory: every concurrent request may already have buffered its full body. This is a separate boundary from the worker-lifetime admission invariant in `PARSER_ADMISSION_CONTROL.md` and the file-backed buffering experiment in `DOCUMENT_UPLOAD_SPOOLING.md`.

## Resource-envelope model

Run:

```sh
python benchmarks/model_upload_admission_envelope.py
python benchmarks/model_upload_admission_envelope.py --worker-processes 4
```

Default assumptions: 10 MiB maximum body, 16 simultaneous requests, 2 upload slots **per worker process**, 1 worker process, and 1 MiB in-memory spool threshold.

The model distinguishes:
- parser gate after body collection: approximate payload peak scales with all concurrent requests;
- upload gate before body consumption: application-owned body payload scales with admitted upload slots;
- spooled uploads after a pre-body gate: Python heap scales with slots × spool threshold, while temporary disk scales with slots × maximum body size after rollover.

**Important process boundary:** an `asyncio.Semaphore` is process-local. With W server worker processes and S slots per worker, aggregate admission can reach W × S uploads. A per-process semaphore is not a global service-wide capacity limit. The calculator includes `--worker-processes` so deployment topology is explicit. A true global cap needs shared admission coordination or a deployment-level concurrency bound.

The model is deliberately arithmetic. It excludes Python object overhead, ASGI/proxy/kernel receive buffers, parser worker memory, SQLite, and unrelated endpoints. It does not prove an end-to-end process-RSS bound. Temporary-disk estimate is zero when the maximum source fits within the in-memory spool threshold; otherwise each rolled-over spool can occupy the full source size on disk.

## Design recommendation

For a future production design, use two independent admission boundaries:

1. **Upload admission before reading the body.** After authentication/authorization and cheap header validation, acquire a bounded upload slot before iterating `request.stream()`. A request waiting for capacity must not first accumulate the full body. Enforce the byte limit incrementally even when Content-Length is absent or dishonest; use Content-Length only for early rejection.
2. **Parser admission through worker completion.** Keep parser capacity owned until the actual isolated worker exits and is reaped, even if the HTTP caller disconnects or is cancelled.

Admission semantics must be explicit:
- choose whether capacity is per-process or global; do not describe a local semaphore as a service-wide bound;
- bound the number of waiters and apply a request/read deadline so slow clients cannot occupy all slots indefinitely;
- if capacity must be global across workers/replicas, use a shared lease/admission primitive with crash-safe expiry, or enforce a hard worker/replica count and divide the budget conservatively;
- release the upload slot in a `finally` path only after the request body/temp-file lifecycle is complete.

If file-backed spooling is adopted, separately budget aggregate temporary disk, enforce read deadlines, use private files, and close/unlink on success, parse error, disconnect, cancellation, timeout, and shutdown. Keep the existing fail-closed sandbox behavior and atomic persistence. Do not add an unsandboxed fallback.

A pre-body application gate does not itself bound buffers already held by a reverse proxy or ASGI server; those layers need separate configured limits.

## Adoption gates

Before implementation:
- add ASGI tests proving the upload slot is acquired before the first body chunk is consumed;
- test missing, false, and oversized Content-Length plus incremental 413 enforcement;
- test slow clients, disconnects, cancellation, timeout, and shutdown for slot/temp-file release;
- run concurrent uploads across supported server worker processes and replicas; verify aggregate admission behavior;
- measure process RSS and temporary-disk high-water under representative concurrency;
- verify parser admission remains held until child process-group cleanup and reaping complete;
- preserve content length/hash, sandbox mounts, workspace/auth policy, and atomic document visibility.

## Evidence boundary

Static source inspection on the current main branch confirms the ordering and the 10 MiB limit. The checked-in model is a scenario calculator, not a runtime benchmark. No production behavior, tests, dependencies, CI, API/schema, auth/ACL, or runtime policy is changed. This research identifies a capacity-control placement gap; it does not claim a reproduced OOM or production incident.
