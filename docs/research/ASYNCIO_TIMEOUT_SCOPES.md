# Research: asyncio timeout scopes and structured task ownership

## Question

Does replacing `asyncio.wait_for()` with `asyncio.timeout()` or wrapping
provider work in `asyncio.TaskGroup` create a hard request deadline?

## Finding

No. All three mechanisms remain cooperative with cancellation.

A coroutine can catch `CancelledError`, perform asynchronous cleanup, and
return a late result. An `asyncio.timeout()` scope around a directly awaited
provider call can therefore exit normally with that late result: the timeout
manager's cancellation was suppressed by the awaited coroutine.

A timeout around a `TaskGroup` behaves differently but is not a hard deadline.
The parent task is cancelled at the deadline; TaskGroup cancels its children
and waits for them to settle before exiting. The timeout is then surfaced as
`TimeoutError`, but only after child cleanup. This preserves structured task
ownership at the cost of caller latency.

## Reproducible experiment

Run:

```sh
python benchmarks/probe_asyncio_timeout_scopes.py
```

The dependency-free synthetic provider sleeps for 30 seconds, catches
cancellation, waits another 200 ms, and returns a late result. With a 50 ms
deadline, Python 3.13 produced:

- Direct `asyncio.timeout()`: late result after about 0.253 s; no TimeoutError.
- `asyncio.timeout()` around `TaskGroup`: TimeoutError after about 0.252 s;
  the group waited for its child to finish cancellation cleanup.

These timings characterize only this synthetic coroutine and local runtime.
They are not production latency or provider-SDK benchmarks.

## Engineering implications

1. Do not treat timeout scopes as transport-level deadlines. Provider adapters
   still need connect/write/read/total timeouts supported by their transports.
2. Use TaskGroup or another explicit owner to keep child tasks observable and
   ensure cancellation cleanup is awaited.
3. Account for the fact that structured cleanup can extend response latency
   beyond the nominal deadline. A prompt response and completed provider work
   are separate lifecycle events.
4. If an API must respond promptly, design an explicit supervisor/cleanup
   policy with bounded cleanup, observable task state, and concurrency
   accounting. Do not simply detach tasks or release capacity while work is
   still active.
5. Adapter contract tests should cover cancellation propagation, suppression,
   delayed acknowledgement, late exceptions, and task ownership independently.

## Evidence boundary

The experiment does not call ModelGateway, FastAPI, a real provider, or a
network transport. It establishes asyncio control-flow behavior only. It does
not establish a production bug or validate a future provider adapter.
No production runtime, API/schema, auth/ACL/workspace policy, dependency,
or CI workflow is changed.

## Related research

PR #1338 established that `wait_for()` waits for cancellation acknowledgement
and that `asyncio.wait()` can expose the caller deadline only while the
pending task remains explicitly owned and cleaned up. This follow-up compares
timeout scopes and structured concurrency; it does not duplicate or replace
that probe.

## References

- Python asyncio task documentation:
  https://docs.python.org/3.13/library/asyncio-task.html#timeouts
- Python TaskGroup documentation:
  https://docs.python.org/3.13/library/asyncio-task.html#task-groups
