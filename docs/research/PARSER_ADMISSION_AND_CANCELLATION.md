# Research: async parser admission and cancellation-safe capacity

## Executive finding

The current `POST /v1/documents/file` handler is `async def`, but calls
`DocumentStore.create_binary()` directly after reading the request body.
That synchronous method performs isolated subprocess parsing, SQLite writes,
base64 persistence, and a follow-up read. The blocking call therefore stalls
the event loop, not just the parser subprocess wait.

The parser worker has a per-process `RLIMIT_AS` ceiling of 768 MiB. This is a
virtual-address-space limit for each worker, not a host-wide RSS budget and
not an aggregate concurrency limit. Offloading without a separate admission
limit can replace event-loop blocking with excessive concurrent workers.

## Source inspection

At main HEAD `a5d84c8dff7880110e2334bab2dc7d35a7fdf494`:

1. `src/humanity_os/app.py:create_binary_document` reads the body
   asynchronously, then calls `documents.create_binary(...)` synchronously.
2. `src/humanity_os/documents.py:DocumentStore.create_binary` invokes
   `parse_document_isolated`, then synchronously chunks, persists the
   extracted content and base64 source, records authorship, and calls `get()`.
3. `src/humanity_os/isolated_document_parser.py:parse_document_isolated`
   writes a temporary source file, launches bubblewrap with `Popen`, and
   waits for the worker synchronously.
4. `src/humanity_os/document_parser_worker.py:_apply_limits` sets
   `RLIMIT_AS=(768 MiB, 768 MiB)` per worker. This does not bound the sum of
   simultaneous workers or the rest of the application process.

The existing `docs/research/ASYNC_DOCUMENT_PARSER_EVENT_LOOP.md` described
this issue but referenced `benchmarks/probe_async_parser_event_loop.py`,
which is absent from the current main tree. This batch supplies a replacement
probe that includes admission and cancellation behavior.

## Prototype

Run:

```sh
python benchmarks/probe_async_parser_admission.py
```

The standard-library-only probe compares:
- synchronous work called inline from an async coroutine;
- `asyncio.to_thread` without an application-level admission limit;
- thread offload guarded by a bounded semaphore whose slot is released only
  when the underlying worker task completes.

Default run (8 requests, 120 ms synthetic work, 5 ms heartbeat, capacity 2):

| Mode | Max active workers | Heartbeat lag p95 |
|---|---:|---:|
| Inline | 1 | 898.263 ms |
| Unbounded thread offload | 7 | 2.712 ms |
| Bounded thread offload | 2 | 4.337 ms |

A second run with capacity 3 also passed the cancellation invariant and
observed a maximum of 3 active workers. In both runs, cancelling one awaiting
request did not release its capacity slot while its worker thread was still
running; the overflow worker started only after a real worker completion.

These values are one synthetic local run, not a performance benchmark for
FastAPI, bubblewrap, SQLite, parser CPU/RSS, or production SLOs. They show
scheduler behavior and the admission/cancellation invariant only.

## Recommended production direction

Prefer offloading the complete synchronous `DocumentStore.create_binary`
call, not just `parse_document_isolated`, so parsing and the synchronous
SQLite persistence/read path all leave the event loop together. The existing
transaction boundaries and fail-closed sandbox behavior should remain intact.

Use the project's existing AnyIO/Starlette stack rather than adding a second
thread pool. A dedicated `anyio.CapacityLimiter` for binary document work is
the most direct candidate:

- invoke `anyio.to_thread.run_sync(documents.create_binary, ...,
  limiter=parser_limiter, abandon_on_cancel=False)`;
- initialize the limiter in application lifespan/startup and share it across
  requests in that application process;
- choose capacity from measured aggregate memory/CPU/disk behavior, not by
  treating the worker's 768 MiB `RLIMIT_AS` as measured resident memory;
- account for deployment worker count: a per-process limiter of N permits up
  to N × process-count workers across the deployment;
- keep the body-size limit and streamed request-body collection before
  dispatching work to the thread.

AnyIO documents that `run_sync` defaults to `abandon_on_cancel=False`, which
shields the waiting task from cancellation until the worker thread completes.
With a dedicated limiter, this keeps the capacity token associated with the
actual thread lifetime. Do not set `abandon_on_cancel=True`: the thread would
continue unchecked after the request task gives up its result.

This thread-cancellation behavior is not a substitute for subprocess cleanup.
The separate parser-worker cancellation research remains relevant: the
subprocess process group must still be terminated and reaped on timeout and
unexpected exceptional exits. Do not introduce an unsandboxed fallback.

## Production acceptance gates (not implemented here)

1. ASGI-level test: a deliberately delayed parser does not delay a lightweight
   endpoint/heartbeat on the same event loop.
2. Admission test: active parser/store calls never exceed the configured
   per-process capacity under a burst.
3. Cancellation test: request cancellation does not release capacity until
   the synchronous worker exits; separately verify subprocess group cleanup.
4. Error-path tests: worker timeout, malformed output, sandbox unavailable,
   and SQLite failure preserve current HTTP mapping and transaction atomicity.
5. Load test on the target deployment topology measuring RSS/PSS, CPU, temp
   disk, queue wait, parser duration, SQLite latency, and event-loop lag.
6. Choose and document a deployment-wide capacity budget that accounts for
   every application worker process and a safety reserve.

## Evidence boundary

Research-only source inspection and a synthetic scheduler prototype. No
production code, API behavior, schema, authentication/authorization policy,
CI workflow, or deployment setting is changed. This is not a reproduced
production outage, a parser security audit, or a production capacity claim.

## References

- [AnyIO threads documentation](https://anyio.readthedocs.io/en/stable/threads.html)
- [AnyIO API reference](https://anyio.readthedocs.io/en/stable/api.html)
