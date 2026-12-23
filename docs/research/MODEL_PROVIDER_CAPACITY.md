# Model provider capacity after caller timeout

## Question

If a caller has a deadline shorter than a provider's cancellation/cleanup time, may
the gateway release its concurrency permit when the caller stops waiting?

## Method

`benchmarks/probe_async_provider_capacity.py` runs a dependency-free asyncio
fixture with one semaphore slot. A synthetic provider call remains active for
80 ms while each caller waits only 10 ms. Two sequential callers are issued.

The unsafe model scopes the semaphore to the caller's wait. The safe model
transfers permit ownership to the provider task and releases it only from the
task completion callback; a strong-reference set retains outstanding tasks.

Run:

```bash
python benchmarks/probe_async_provider_capacity.py
```

## Expected invariant

- Caller-owned permit: the first caller times out and releases the only slot
  while its provider task is still active. The second call starts, so observed
  provider concurrency reaches 2 despite a configured capacity of 1.
- Task-owned permit: the caller deadline still returns promptly, but the
  provider task retains the permit until actual completion. Maximum active
  provider calls remains 1.

The script asserts both outcomes, including cleanup of retained tasks.

## Interpretation and limits

This demonstrates an ownership/accounting invariant, not a production incident,
throughput benchmark, provider SDK behavior, or end-to-end ModelGateway test.
It does not prescribe a specific implementation. A real adapter must combine
transport-level connect/read/write/total deadlines, bounded task retention,
shutdown behavior, exception observation, and capacity release on actual task
completion. If provider tasks can hang forever, task-owned permits correctly
prevent over-admission but can exhaust capacity; a transport-level hard deadline
and explicit stuck-task policy are still required.

No production runtime, API, schema, auth/ACL/workspace policy, dependency,
test suite, CI workflow, or WAL configuration is changed.
