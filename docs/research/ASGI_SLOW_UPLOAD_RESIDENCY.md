# Slow-upload residency at the ASGI ingress boundary

## Question

How much longer does a request retain its already-received body chunks when clients deliver the same upload slowly, and how does concurrent slow delivery affect the Uvicorn worker's resident memory?

This complements the fast chunked-upload probe in PR #1714. That probe isolates the list-plus-join peak; this experiment isolates the time dimension of the same buffering policy.

## Source finding

In `src/humanity_os/app.py`, `create_binary_document()` appends each `Request.stream()` part to `list[bytes]` and only calls `b"".join(body)` after the stream completes. The aggregate 10 MiB check bounds accepted body size, but it does not release earlier chunks while a client is still transmitting. Therefore a slow client can extend the lifetime of partial body allocations; multiple concurrent slow clients can retain multiple partial lists simultaneously.

This is a source-level lifecycle observation, not evidence of a production incident or a denial-of-service exploit.

## Prototype

`benchmarks/probe_asgi_slow_upload_residency.py` starts a separate Uvicorn process and sends concurrent chunked uploads over loopback. The client yields fixed-size chunks with a configurable delay. The parent samples the server process's `/proc/<pid>/status` `VmRSS` every 10 ms while requests are in flight.

The real FastAPI route, Starlette `Request.stream()`, Uvicorn transport, route-level size guard, and list-to-join assembly remain active. Only `DocumentStore.create_binary()` is replaced by an integrity-checking sink. Each response must report the exact byte count and SHA-256.

Example:

```sh
python benchmarks/probe_asgi_slow_upload_residency.py --size-mib 4 --concurrency 4 --chunk-kib 64 --delay-ms 25
```

Repeat with a fast sender (`--delay-ms 0`), slower senders, different chunk sizes, and concurrency levels. Each run starts a fresh server process.

## Evidence boundary

- The checked-in prototype has not yet been executed in this environment; no RSS or latency result is claimed.
- RSS is a process-level metric and includes interpreter, application, allocator, and server overhead. It is not per-request attribution or PSS.
- Loopback Uvicorn does not model reverse-proxy buffering, TLS, cgroups, multiple workers, network backpressure, or production request distributions.
- The sink bypasses parser/OCR and SQLite persistence. The probe does not model temporary disk or parser child memory.
- Client chunk pacing is synthetic. It is not a complete slowloris/security test and does not justify a timeout or concurrency default.

## Research conclusion and adoption gates

The existing body-size limit is a byte bound, not a time bound or an aggregate service-wide admission bound. A deployment-safe ingress policy needs independent controls for: (1) maximum body bytes, (2) request-body receive deadline / minimum progress policy, (3) concurrent in-flight upload admission before unbounded accumulation, and (4) worker-count multiplication or shared admission when a global cap is required.

Before changing production behavior, measure through the actual reverse-proxy and worker topology; test disconnect/cancellation cleanup; specify whether the proxy or application owns body timeouts; and ensure rejection occurs without weakening the existing streaming byte-count guard. Do not infer a safe timeout or concurrency threshold from this synthetic probe alone.
