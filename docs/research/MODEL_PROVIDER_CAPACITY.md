# Model provider capacity after caller timeout

## Question

If a caller's end-to-end deadline expires while it is waiting for provider
capacity or while provider work is still running, how should admission and
capacity ownership behave?

## Method

`benchmarks/probe_async_provider_capacity.py` runs a dependency-free asyncio
fixture with one semaphore slot. A synthetic provider call runs for 80 ms and
each caller has a 10 ms deadline. The deadline is measured from before
semaphore acquisition, so admission wait and provider wait share one budget.

Run:

```bash
python benchmarks/probe_async_provider_capacity.py
```

## Expected invariant

- **Caller-owned permit (unsafe):** the first caller stops waiting after its
  deadline and releases the only slot while its provider task remains active.
  The second caller can start another provider call, so observed concurrency
  reaches 2 despite a configured capacity of 1.
- **Task-owned permit (safe):** the provider task retains the permit and a
  strong reference until it actually completes. The second caller's deadline
  includes its semaphore wait; it returns without starting provider work when
  the slot remains occupied. Observed provider concurrency stays at 1.

The probe asserts both concurrency outcomes and that the second safe caller
returns within a small scheduling tolerance of its deadline. It then drains
the retained task and verifies that the permit owner is cleaned up.

## Interpretation and limits

This demonstrates a narrow ownership and deadline-accounting invariant, not a
production incident, throughput benchmark, provider SDK behavior, or
end-to-end ModelGateway test. It does not prescribe a specific implementation.
A real adapter must combine transport-level connect/read/write/total deadlines,
bounded task retention, shutdown behavior, exception observation, and capacity
release on actual task completion.

A deadline that includes admission wait may expire before provider work starts.
That is intentional: a bounded system should reject or time out overload rather
than accumulate unbounded waiting request tasks. If provider tasks can hang
forever, task-owned permits correctly prevent over-admission but can exhaust
capacity; transport-level deadlines and an explicit stuck-task policy are
still required.

No production runtime, API, schema, auth/ACL/workspace policy, dependency,
test suite, CI workflow, or WAL configuration is changed.
