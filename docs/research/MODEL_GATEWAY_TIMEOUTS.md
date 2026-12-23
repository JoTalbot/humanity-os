# Research: model gateway timeout and provider cancellation

## Question

Does `ModelGateway.generate()`'s `asyncio.wait_for(provider.generate(...), timeout=...)`
guarantee that the request returns within `timeout_seconds`?

## Finding

No. The timeout is a cooperative cancellation deadline, not a hard wall-clock
upper bound. `asyncio.wait_for()` cancels the provider task when its timeout
expires, then waits for that task to finish cancellation. Provider code can
catch `asyncio.CancelledError`, perform asynchronous cleanup, and even return
a late result. In that case `wait_for()` can return that result after the
configured timeout rather than raising `TimeoutError`.

This is not evidence of a current production incident. The repository ships no
network provider adapter, and `ModelProvider` explicitly says implementations
must enforce their own limits. The finding is an integration contract and
capacity-planning concern for future adapters.

## Reproducible probe

Run:

```sh
python benchmarks/probe_model_gateway_timeout.py
```

The dependency-free probe uses a synthetic provider that suppresses task
cancellation for 200 ms. On the observed Linux/Python runtime:

- `asyncio.wait_for(..., timeout=0.05)` returned a late result after about
  0.251 s (roughly 5x the configured timeout).
- `asyncio.wait(..., timeout=0.05)` observed the caller deadline after about
  0.050 s; cancellation cleanup then took a further 0.200 s while the task
  remained strongly referenced and awaited.

These are deterministic synthetic timings, not production latency benchmarks.
They demonstrate the asyncio cancellation contract, not a provider SDK defect.

## Design implications

1. Treat gateway timeout as a cooperative cancellation request unless a
   provider adapter guarantees a transport-level deadline.
2. Require provider-specific connect, write, read, and total-request timeouts
   where supported; propagate a monotonic end-to-end deadline to each stage.
3. Do not detach timed-out provider tasks and forget them. Retain ownership,
   observe late exceptions/results, and keep concurrency capacity accounted
   for until the underlying operation has actually settled.
4. If the API must return promptly at its own deadline, separate request
   completion from task cleanup explicitly. A prompt response does not mean
   provider work has stopped.
5. Add adapter contract tests for cooperative cancellation, delayed
   cancellation acknowledgement, cancellation suppression, and late failure.
   Measure cancellation latency separately from request latency.

A naive switch from `wait_for` to `asyncio.wait` is not a complete fix: it can
make the caller observe a deadline promptly while leaving provider work alive.
A safe implementation needs provider transport deadlines and explicit task
ownership/capacity accounting.

## Evidence boundary

The probe does not invoke `ModelGateway`, FastAPI, a real provider, or network
I/O. It does not measure throughput, memory, or external SDK behavior. No
production runtime, API, schema, auth/ACL/workspace policy, dependency, or CI
workflow is changed. This is research/prototype material only.

The first PR attempt (#1331) used a branch based on an older main and its
merge-ref CI stopped at Ruff: two UP032 findings (prefer f-strings) and one
RUF059 finding (unused unpacked variable). This refreshed branch is based on
current main and corrects all three lint findings; the old PR is superseded
rather than treated as validated.

## References

- Python 3.11 asyncio task documentation, `asyncio.wait_for()` and
  `asyncio.wait()`: https://docs.python.org/3.11/library/asyncio-task.html#asyncio.wait_for.
  The documentation explicitly states that `wait_for()` waits until the
  awaited future is actually cancelled, so total wait time may exceed the
  timeout; `wait()` returns pending tasks without cancelling them.
