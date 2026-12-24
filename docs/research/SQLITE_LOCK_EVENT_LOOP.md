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


## Adjacent async route: claim-graph reasoning before answer generation

A follow-up source audit on the same main snapshot identified a second synchronous storage path in a different async endpoint. This is a separate observation from the `/v1/documents/answer` path above.

At the inspected main snapshot:

- `src/humanity_os/app.py` declares `POST /v1/answers` as `async def generate_source_grounded_answer`.
- When `root_claim_id` is supplied, the handler calls `reasoning.run(...)` synchronously before it reaches `await answer_service.answer(...)`.
- `ReasoningEngine.run()` is a regular synchronous method. Its bounded breadth-first traversal calls synchronous `ClaimGraphStore.get_claim()` and `list_relations()`, then synchronous `KnowledgeStore.get()`, `EvidenceAssessmentStore.latest_for_knowledge()`, and `ClaimAssessmentStore.latest_for_claims()`; it finally inserts the reasoning-run record through a synchronous SQLite connection.
- The inspected graph and reasoning store methods open SQLite connections synchronously. `ReasoningEngine._connect()` configures `sqlite3.connect(..., timeout=10)`.
- Request bounds are `max_nodes <= 50`, `max_depth <= 5`, and each visited node's relation query is capped at 100 rows. These bounds constrain work volume but do not make synchronous calls non-blocking.

This means a contended SQLite operation anywhere in the reasoning path can stall the event loop before provider generation begins. The same applies to ordinary synchronous query and payload-validation work even without lock contention. No production stall or user-visible incident is established by this source audit.

### Evidence and limits

- Source inspection only; no real `ReasoningEngine.run()` request, production database, concurrent API load, or lock-contention integration test was executed.
- The earlier synthetic probe measures the generic blocking semantics of a synchronous SQLite lock wait. It does not exercise the claim-graph reasoning path and must not be presented as a measurement of this endpoint.
- The 50-node / 5-depth / 100-relations-per-node limits are request-level bounds, not a measured latency or memory ceiling.
- No production change is proposed in this research batch. A future implementation must preserve workspace/principal filters, private-source visibility, relation traversal semantics, and append-only reasoning-run persistence.

### Follow-up acceptance gates

1. Add an application-level regression that exercises `POST /v1/answers` with `root_claim_id` while a second SQLite connection holds `BEGIN IMMEDIATE`; assert an independent coroutine heartbeat continues.
2. Cover both graph reads and the final `reasoning_runs` write, including denial/error paths and unchanged append-only semantics.
3. Measure concurrent requests, worker-pool queue delay, and cancellation behavior before selecting any offload strategy.
4. Keep authorization and workspace predicates inside the authoritative store methods; thread offload must not bypass or weaken them.


The adjacent-route audit above was checked against current `main` HEAD `0a8e78d74ac0814c5aa5a04d9ae534412f77afd8`; inspected file blobs: `app.py` `6e7214fde3be2b3693f80c480fed98f1c5994a2a`, `reasoning.py` `5f1737df16a7795cca6c32a6106eb250e1133c12`, `claim_graph.py` `e753ab0ca0e158fef0c95f6d9a04c12a49af3d2a`, `claim_assessments.py` `3932fb36414b6e5e97b93b12c053c231d558f6c9`, and `evidence.py` `017283d5dad104297c37cdcad46edfd3967d1822`.
