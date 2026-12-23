# Whole-body versus chunked response ownership: ASGI-boundary probe

## Question

The source-download path currently returns a complete byte string through Starlette `Response`. A previous probe established that complete response bodies remain referenced while the modeled downstream ASGI `send` is blocked. This follow-up asks a narrower question: what does an application-level, pull-driven chunk producer change in the amount of payload passed to a blocked send?

## Method

Run:

```bash
python benchmarks/probe_asgi_streaming_retention.py
python benchmarks/probe_asgi_streaming_retention.py --concurrency 8 --size-mib 8 --chunk-kib 64
```

The standard-library probe compares:
- **whole**: materialize the full response body before the first send;
- **stream**: generate one bounded chunk on demand and await its send before producing the next chunk.

Both modes use identical deterministic payload chunks, a barrier that blocks the first send for every concurrent worker, incremental SHA-256, exact byte-count checks, and full task completion assertions.

## Interpretation

The synthetic model should show the application passing approximately `concurrency × body_size` bytes at the blocked-send barrier for whole-body responses, versus approximately `concurrency × chunk_size` for the pull-driven chunk producer. The latter is an ownership property of this producer model, not a measured memory saving in FastAPI, Starlette, Uvicorn, the kernel, TLS, or a reverse proxy.

## Production implications and gates

A real streaming endpoint could reduce application-side full-body retention, but it is not a drop-in change. Before adoption, measure the actual route under slow clients and verify:
1. authorization completes before any source bytes are emitted;
2. the complete stored payload is integrity-checked before the first byte is sent (or the API contract explicitly accepts a different integrity guarantee);
3. `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, content length/type, and error semantics remain correct;
4. disconnect and cancellation close database cursors/transactions and release bounded capacity;
5. concurrent slow clients have explicit admission and time limits;
6. end-to-end RSS/PSS is measured in the server process with the actual ASGI server and deployment path.

No production streaming migration, threshold, or capacity recommendation follows from this probe.

## Evidence boundary

This is a synthetic ASGI-send ownership model. It does not instantiate FastAPI/Starlette/Uvicorn, sockets, TLS, HTTP proxies, or a database; it does not measure RSS/PSS; and it does not prove that a real server releases chunk buffers at the same boundary. The benchmark verifies payload length and SHA-256 only. Timings are incidental and must not be treated as throughput or latency results.
