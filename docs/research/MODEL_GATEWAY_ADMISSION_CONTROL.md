# Model Gateway: admission-control capacity probe

**Status:** research-only prototype; no production behavior is changed.

## Question

The current `ModelGateway.generate()` invokes the injected provider directly and
wraps it in `asyncio.wait_for()`. The gateway validates per-request prompt and
output sizes and has a request timeout, but this class has no explicit
provider-wide concurrency limit or bounded admission queue. A timeout limits
the lifetime of an individual cooperative call; it does not limit how many
calls can be admitted concurrently.

The application creates one gateway per app instance. Any future concurrency
limit stored only in that instance would be process-local, so a multi-worker
deployment could multiply the effective provider concurrency by the worker
count.

## Prototype

Run:

```sh
python benchmarks/probe_model_gateway_admission.py \
  --requests 256 --concurrency 8 --queue-capacity 16 --service-ms 10
```

The dependency-free synthetic probe compares:

1. **Unbounded dispatch:** every burst request immediately starts provider work.
2. **Semaphore:** all request tasks are created, but only a fixed number enter
   provider work. This caps provider concurrency, not the number of waiting
   request tasks.
3. **Bounded admission:** a fixed worker pool plus a bounded queue; requests
   beyond active workers + queue capacity are rejected immediately.

Use `--fail-every N` to inject an ordinary provider exception on every Nth
request. The probe separately counts completed, failed, and cancelled work,
checks that all accepted work is accounted for, and asserts the outstanding
(active + queued) bound for bounded admission. Semaphore waiter accounting is
per-task, so cancellation while waiting cannot decrement another task's count.
Latency p95 uses the nearest-rank definition.

## Observations

Python 3.13, Linux, synthetic `asyncio.sleep` provider, 1024 simultaneous
requests, 16 provider slots, 64 waiting queue slots, 25 ms simulated service:

| Strategy | Accepted | Rejected | Peak provider calls | Peak waiters | Peak queue | Mean accepted latency | p95 accepted latency | Wall time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Unbounded | 1024 | 0 | 1024 | 0 | 0 | 51.44 ms | 92.07 ms | 118.39 ms |
| Semaphore | 1024 | 0 | 16 | 1008 | 0 | 832.29 ms | 1562.33 ms | 1645.18 ms |
| Bounded admission | 80 | 944 | 16 | 0 | 64 | 77.16 ms | 128.17 ms | 129.71 ms |

The semaphore waiter count was corrected in a follow-up audit: active tasks are
removed from the `waiting` counter immediately after acquiring the semaphore,
so `waiting` already represents blocked tasks only. Subtracting `concurrency`
a second time undercounted the peak by 16. The corrected 1024-request / 16-slot
scenario reports 1008 waiting tasks; this correction changes the queue metric,
not the provider-concurrency or latency measurements.

A failure-injection smoke used 257 requests, concurrency 8, queue capacity 16,
1 ms simulated service, and `--fail-every 7`. The bounded strategy admitted
24 requests, rejected 233, completed 21 and recorded 3 provider failures.
Peak outstanding work was 24 (8 active + 16 queued), peak provider concurrency
was 8, and the queue drained to zero. All accepted work was accounted for and
the worker pool remained available after each injected failure. This is a
single deterministic synthetic smoke, not a statistical benchmark.

These are synthetic runs, not a statistically stable benchmark or a prediction
of real provider latency. The unbounded strategy has the shortest wall time
only because the fake provider has no real capacity constraint; real providers
typically rate-limit, queue, or fail under this fan-out. Semaphore throttling
protects the provider but still permits an unbounded population of waiting
ASGI/request tasks. Bounded admission trades immediate overload rejection for
a hard bound on active + queued work.

## Architecture implications

- Keep the existing per-request timeout; do not mistake it for admission control.
- If provider capacity needs protection, define a provider-scoped concurrency
  budget and an explicit overload policy (for example HTTP 429/503 with
  `Retry-After`).
- A semaphore alone is insufficient when the goal is to bound queued work or
  memory. Admission must happen before creating a large population of waiters.
- Decide whether limits are per process, per provider credential, or global.
  Per-process limits multiply across ASGI workers and replicas; a global limit
  needs shared coordination or provider-side enforcement.
- Cancellation cleanup must retain ownership of provider tasks until they
  finish or are safely cancelled. Do not detach tasks merely to return a fast
  timeout response.
- Expose bounded metrics only: active, queued, rejected, timeout counts and
  latency histograms. Do not log prompts, completions, credentials, or raw
  provider exception details.

## Limitations and next experiment

This probe still does not measure RSS, real HTTP connection pools, provider
rate limits, ASGI scheduling, multiple processes, cancellation of a worker
during queue drain, non-cooperative cancellation, or token/cost quotas. The
failure injection covers ordinary provider exceptions only. Before
implementation, run an ASGI-level burst test with a deterministic provider,
cancellation-resistant provider, multiple workers, and explicit 429/503
behavior. Record memory and queue bounds, not just throughput.

No production code, API contract, auth/ACL policy, schema, dependencies, or CI
workflow changes are proposed by this research note.
