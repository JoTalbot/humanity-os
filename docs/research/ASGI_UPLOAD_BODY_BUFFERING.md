# ASGI binary upload body buffering: focused probe

## Question

What process-memory peak does the existing POST /v1/documents/file request path add while multiple streamed uploads are being assembled, before the parser and SQLite persistence work begins?

## Current implementation

On current main (98812fddb23b89a4905e4d9ccc1e7f519d132396), src/humanity_os/app.py implements the route as follows:

- Iterates request.stream(), so the route does not call Starlette's request.body().
- Appends every received bytes part to a Python list and increments total.
- Checks the 10 MiB cap only after the ASGI server has already delivered the current part.
- Calls b"".join(body) after the stream ends, creating a contiguous upload buffer while the list still owns the individual chunks.
- Passes the joined buffer to DocumentStore.create_binary().

This is a source-level observation, not a demonstrated production memory incident. The size cap bounds accepted aggregate bytes, but the list-to-join transition creates an additional copy. A single oversized ASGI part is allocated before the route can reject it.

## Prototype

benchmarks/probe_asgi_upload_body_buffering.py starts a real Uvicorn server in a child process, sends concurrent chunked HTTP uploads over loopback, and reads the server process's VmHWM and VmRSS from /proc.

The FastAPI route, Starlette Request.stream(), Uvicorn HTTP server, and HTTP transport are real. DocumentStore.create_binary() is replaced with a sink that verifies byte count and SHA-256 and retains the base64 text representation. This isolates request-body assembly and the immediately following representation cost without invoking PDF parsing or production persistence.

Run from the repository root:

```sh
python benchmarks/probe_asgi_upload_body_buffering.py --size-mib 10 --concurrency 4 --chunk-kib 64 --repetitions 3
```

Vary concurrency and chunk size independently. Each repetition uses a fresh server process and temporary database. The client runs in the parent process, so its payload buffers are not included in the server's /proc measurements.

## Evidence boundary

- The prototype has not yet been executed against a source checkout; no measured RSS numbers are claimed here.
- VmHWM is a process high-water RSS measurement, not PSS and not a per-request attribution.
- The sink intentionally bypasses the real parser, OCR, DocumentStore SQL writes, SQLite page cache/WAL, and the parser child process.
- Loopback Uvicorn does not reproduce reverse-proxy buffering, TLS termination, container memory accounting, multiple Uvicorn workers, or production traffic distributions.
- The test body is deterministic synthetic bytes. It validates exact length and SHA-256, not parser behavior or content entropy.
- A single large ASGI part can still be allocated by the server before route-level accounting sees it; this probe does not establish the maximum part size delivered by every server/proxy configuration.

## Research conclusion

The source path has a bounded accepted payload but an avoidable list-plus-join copy at the ASGI-to-store boundary. The prototype is designed to measure that boundary with a separate server process; until it is run on the target deployment topology, it does not justify a concurrency limit or production migration.

A follow-up design should compare bounded spooling/stream-to-file against list-plus-join using the same real HTTP route, while specifying temporary-disk quotas, cleanup on cancellation/disconnect, parser input contract, and per-worker admission control. Do not change the production upload contract based on this probe alone.
