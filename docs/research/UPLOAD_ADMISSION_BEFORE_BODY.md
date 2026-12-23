# Research: acquire upload capacity before consuming request bodies

## Finding

The current `POST /v1/documents/file` route in `src/humanity_os/app.py` iterates `request.stream()`, retains each chunk in a `list[bytes]`, and only after the stream completes calls `documents.create_binary(filename, b"".join(body), ...)`. The parser limit is `MAX_SOURCE_BYTES = 10 * 1024 * 1024` in `src/humanity_os/document_parsers.py`.

The `b"".join(body)` expression creates a complete immutable payload while the original chunk list remains live in the route frame. For a maximum-size request, the payload bytes alone can therefore approach two copies (about 20 MiB), excluding chunk/object overhead. This is not a measured RSS figure; it is a direct consequence of the current object lifetimes.

A parser-admission gate acquired only when `documents.create_binary` starts is too late to bound upload-body memory: every concurrent request may already have buffered its full body. This is a separate boundary from the worker-lifetime admission invariant in `PARSER_ADMISSION_CONTROL.md` and the file-backed buffering experiment in `DOCUMENT_UPLOAD_SPOOLING.md`.

## Resource-envelope model

Run:

```sh
python benchmarks/model_upload_admission_envelope.py
```

Default assumptions: 10 MiB maximum body, 16 simultaneous requests, 2 upload slots, and 1 MiB in-memory spool threshold.

The model distinguishes:
- parser gate after body collection: approximate payload peak scales with all concurrent requests;
- upload gate before body consumption: application-owned body payload scales with admitted upload slots;
- spooled uploads after a pre-body gate: Python heap scales with slots × spool threshold, while temporary disk scales with slots × maximum body size.

The model is deliberately arithmetic. It excludes Python object overhead, ASGI/proxy/kernel receive buffers, parser worker memory, SQLite, and unrelated endpoints. It does not prove an end-to-end process-RSS bound.

## Design recommendation

For a future production design, use two independent admission boundaries:

1. **Upload admission before reading the body.** After authentication/authorization and cheap header validation, acquire a bounded upload slot before iterating `request.stream()`. A request waiting for capacity must not first accumulate the full body. Enforce the byte limit incrementally even when Content-Length is absent or dishonest; use Content-Length only for early rejection.
2. **Parser admission through worker completion.** Keep parser capacity owned until the actual isolated worker exits and is reaped, even if the HTTP caller disconnects or is cancelled.

If file-backed spooling is adopted, separately budget aggregate temporary disk, enforce read deadlines, use private files, and close/unlink on success, parse error, disconnect, cancellation, timeout, and shutdown. Keep the existing fail-closed sandbox behavior and atomic persistence. Do not add an unsandboxed fallback.

The upload slot should be released in a `finally` path only after the request body/temp-file lifecycle is complete. Waiting requests should be bounded and receive a deterministic overload response or bounded wait policy. A pre-body application gate does not itself bound buffers already held by a reverse proxy or ASGI server; those layers need separate configured limits.

## Adoption gates

Before implementation:
- add ASGI tests proving the upload slot is acquired before the first body chunk is consumed;
- test missing, false, and oversized Content-Length plus incremental 413 enforcement;
- test slow clients, disconnects, cancellation, timeout, and shutdown for slot/temp-file release;
- run concurrent uploads across supported worker processes and measure process RSS plus temporary-disk high-water;
- verify parser admission remains held until child process-group cleanup and reaping complete;
- preserve content length/hash, sandbox mounts, workspace/auth policy, and atomic document visibility.

## Evidence boundary

Static source inspection on the current main branch confirms the ordering and the 10 MiB limit. The checked-in model is a scenario calculator, not a runtime benchmark. No production behavior, tests, dependencies, CI, API/schema, auth/ACL, or runtime policy is changed. This research identifies a capacity-control placement gap; it does not claim a reproduced OOM or production incident.
