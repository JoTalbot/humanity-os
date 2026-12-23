# Research: bounded parser admission and cancellation-safe offload

## Executive finding

The parser event-loop research in PR #1575 identifies a synchronous subprocess wait inside an async upload route. Moving that call to a thread is necessary to keep the event loop responsive, but a plain semaphore around `await asyncio.to_thread(...)` is not sufficient for bounded concurrency.

When the request coroutine is cancelled, cancellation propagates to the awaiter/future but does not stop a Python function already running in a worker thread. A semaphore context manager then releases its permit while the underlying thread continues. A subsequent request can start another parser, exceeding the configured concurrency limit.

## Prototype

`benchmarks/probe_parser_admission_control.py` compares:

1. A naive `asyncio.Semaphore(1)` around `asyncio.to_thread`.
2. A research-only `BoundedOffloader` with separate active-worker and total-admission bounds.

The prototype shields the worker task from request cancellation. The active permit and admission slot are released only by the worker task's completion callback. A total accepted-work limit bounds both active work and queued waiters; excess requests receive an explicit overload result rather than accumulating unbounded tasks.

## Observed synthetic result

Executed the checked-in probe with Python 3.13 on Linux:

- Naive semaphore: configured limit 1, observed worker concurrency high-water 2 after cancelling the first request while its thread was still running.
- Bounded offloader: configured 2 active + 2 waiting; 4 requests admitted, 2 rejected; cancelling a client did not free the still-running worker's slot; observed worker concurrency high-water remained 2; admission slots returned to 0 after drain.
- Process exit code: 0.

These are deterministic scheduling observations using a 200 ms `time.sleep` stand-in. They are not measurements of parser memory, CPU, bubblewrap, ASGI throughput, or production load.

## Architecture implications

- Thread offload and admission control must be designed together. A request-scoped semaphore is unsafe if cancellation releases capacity before the blocking worker exits.
- Bound both active workers and accepted waiters. A bounded active count alone can still permit an unbounded queue of waiting coroutines and retained upload bytes.
- Hold capacity until the actual worker completion, not until the HTTP caller stops waiting.
- Define shutdown behavior: stop accepting new work, allow a bounded grace period, then terminate/reap child process groups using the parser's existing fail-closed cleanup path.
- Decide whether queued requests wait briefly or receive immediate 429/503 with a retry hint. Do not silently fall back to unsandboxed parsing.
- Capacity must account for the parser's per-worker OS resource limits and worst-case aggregate memory; this prototype does not choose a production worker count.

## Adoption gates

Before production implementation, add ASGI-level tests proving:
1. A delayed parser does not block an unrelated lightweight request.
2. Active parser subprocesses never exceed the configured bound under concurrent uploads.
3. Cancelling a client does not release capacity until the child process has exited and been reaped.
4. Waiting requests are bounded and overload responses are deterministic.
5. Timeout, cancellation, shutdown, and spawn failure preserve process-group cleanup and fail-closed sandbox behavior.
6. Document persistence remains atomic and no partially parsed document becomes visible.

Coordinate with parser worker cleanup work in PR #1307 and the event-loop finding in PR #1575. Prefer the project's AnyIO/Starlette primitives for the production integration, but preserve the worker-lifetime ownership invariant demonstrated here.

## Evidence boundary

This is a standalone concurrency prototype only. It does not import the application, start FastAPI/Uvicorn, launch bubblewrap, parse documents, exercise SQLite, or validate actual memory limits. No production defect beyond the source-level event-loop blocking finding is asserted, and no production code change is proposed by this PR.
