# Research: SQLite lock waits and asyncio event-loop responsiveness

## Question

Can a synchronous SQLite operation that waits for a writer lock stall unrelated coroutine progress when it is called from an async request path?

## Current source path inspected

At main HEAD `2cfff133128d980f090c50d25dfe0455aaec097c`:

- `src/humanity_os/app.py` declares `POST /v1/documents/answer` as `async def answer_from_documents` and awaits `answer_service.answer(...)`.
- `src/humanity_os/answering.py` implements `AnswerService.answer` as async, but calls synchronous `documents.prepare_context(...)`, then later synchronous `documents.get_source_chunk(...)` and `documents.verify_source(...)` after awaiting the provider.
- `src/humanity_os/documents.py` uses synchronous `sqlite3.connect(..., timeout=10)` in its store connection helper; the inspected search/get/verification path performs synchronous SQLite work.
- FastAPI's ordinary `def` endpoints are dispatched through its threadpool, but this async answer route runs its synchronous store calls inline on the event-loop thread. This is a distinct boundary from the already documented isolated parser-worker path.

This is a source-level call-path observation. It does not establish that a production lock wait has occurred or that users have experienced a stall.

## Synthetic probe

Run:

```bash
python benchmarks/probe_sqlite_lock_event_loop.py
```

The stdlib-only probe starts a separate thread that holds `BEGIN IMMEDIATE` on a temporary SQLite database. An asyncio task then performs a contended insert either directly on the event-loop thread or through `asyncio.to_thread`. A separate 5 ms ticker measures whether unrelated coroutine progress continues during the lock wait.

## Reference run

Python 3.13.5 / SQLite 3.46.1; five repetitions per mode; writer lock held for 180 ms; connection busy timeout 800 ms.

| Mode | Median write wait | Median maximum ticker gap | Median ticker samples |
|---|---:|---:|---:|
| Direct synchronous call | 233.3 ms | 238.1 ms | 29 |
| Offloaded to worker thread | 235.7 ms | 5.7 ms | 74 |

The lock-wait duration was similar in both modes. The difference was event-loop responsiveness: the direct call created a roughly 238 ms scheduling gap, while the offloaded call allowed the 5 ms ticker to continue. This is a synthetic demonstration of blocking semantics, not an application latency benchmark.

## Interpretation

1. The async answer path has a synchronous SQLite boundary both before provider generation and during post-generation source revalidation.
2. SQLite's configured busy timeout is a maximum lock-wait budget, not a guarantee that waiting is non-blocking for the caller.
3. If another connection/process holds a conflicting write lock, a synchronous SQLite call made inline from this async path can monopolize the event-loop thread for a material portion of the busy timeout.
4. Offloading is not a drop-in patch: it requires deliberate threadpool capacity, cancellation semantics, connection ownership, and consistent treatment of every synchronous store operation in the async call path.

## Suggested follow-up gates

- Add an application-level regression with a real `DocumentStore` and a second SQLite connection holding `BEGIN IMMEDIATE`; assert an independent coroutine heartbeat continues while the answer path waits.
- Exercise both pre-provider context preparation and post-provider source revalidation.
- Measure queue delay and threadpool saturation under concurrent requests; do not merely compare one lock wait.
- Preserve the exact source revalidation and authorization predicates when changing execution context.
- Select an offload policy only after measuring threadpool capacity and cancellation/cleanup behavior.

## Evidence limits

- The checked-in probe has not been run from a repository checkout; the equivalent harness was run in the assistant's Python 3.13.5 / SQLite 3.46.1 environment.
- No repository pytest, Ruff, package build, GitHub Actions exact-head CI, production runtime, or real FastAPI request was executed.
- No production defect, user-facing incident, throughput improvement, or recommended timeout value is claimed.
- No production code, tests, schema, dependencies, CI workflows, auth/ACL behavior, `main`, or foreign branches changed.
