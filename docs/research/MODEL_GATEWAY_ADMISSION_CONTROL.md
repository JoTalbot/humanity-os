# Model-gateway admission-control benchmark

## Research question

What is the queueing trade-off when concurrent model-provider work is bounded by a semaphore instead of allowing every caller to start immediately?

The current `ModelGateway` validates one request and applies a per-request timeout, but it does not itself impose a process-wide concurrency limit. A provider adapter may have its own capacity limits; this probe does not assume otherwise. The benchmark isolates the admission-control mechanism so a future design discussion can distinguish provider service time from time spent waiting for a slot.

## Run

```bash
python benchmarks/benchmark_model_gateway_admission.py --requests 200
```

The stdlib-only probe uses a seeded synthetic provider workload and compares an unbounded scenario with configurable semaphore limits:

```bash
python benchmarks/benchmark_model_gateway_admission.py \
  --requests 120 --base-ms 5 --jitter-ms 8 --tail-probability 0.05 \
  --tail-ms 40 --seed 20261223 --limits unbounded,1,4,8,16
```

Every scenario receives the same pre-generated service-time sequence. The probe reports maximum in-flight work, total elapsed time, throughput, end-to-end p50/p95 latency, and p95 queue wait. It performs no network calls, creates no persistent files, and does not import or contact a configured HUMANITY OS provider.

## Synthetic reference run

A Python 3.13 execution of the benchmark algorithm used 120 requests, base service time 5 ms, exponential jitter mean 8 ms, 5% probability of an additional 40 ms tail, seed `20261223`. Results are one local run, rounded:

| Admission limit | Max in flight | Throughput req/s | Latency p50 | Latency p95 | Queue wait p95 |
|---:|---:|---:|---:|---:|---:|
| Unbounded | 120 | 2,011.57 | 11.18 ms | 48.31 ms | 0.00 ms |
| 1 | 1 | 59.04 | 1,181.80 ms | 1,982.92 ms | 1,963.57 ms |
| 4 | 4 | 241.18 | 292.05 ms | 483.00 ms | 472.34 ms |
| 8 | 8 | 476.55 | 149.84 ms | 245.51 ms | 232.56 ms |
| 16 | 16 | 906.97 | 72.41 ms | 123.08 ms | 109.84 ms |

The measured peak exactly respected each configured cap. Under this synthetic workload, smaller limits reduce simultaneous work but substantially increase queue wait and end-to-end latency. The unbounded scenario is not a recommendation: it simply starts all tasks and therefore has no admission queue in this single-process simulation.

## Architectural implications

- A semaphore is a simple concurrency bound, not a complete admission-control policy. It does not bound the number of waiting tasks, enforce per-workspace fairness, or provide overload rejection. This benchmark uses `asyncio.gather()` to schedule all request tasks up front, so it deliberately measures active-work limiting, not bounded ingress or memory use.
- A process-local semaphore does not coordinate multiple worker processes or hosts. `asyncio` synchronization primitives are not thread-safe; a deployment-wide quota requires a shared coordinator or provider-side enforcement.
- `asyncio.gather()` propagates the first exception by default but does not cancel its other submitted awaitables. A production worker pool should explicitly define sibling-task failure and shutdown behavior; structured task ownership such as `TaskGroup` may be a better fit than an untracked task fan-out.

- A concurrency cap must be selected against provider quotas, timeout budgets, expected service-time distribution, worker count, and observed queue depth. The benchmark's synthetic values cannot determine a production cap.
- If callers can wait indefinitely to acquire a slot, a request timeout that starts only after admission may not bound total caller latency. Any future design must define whether the deadline includes queue wait, and must test cancellation and slot release.
- A production design should separately consider bounded queue capacity, explicit overload responses, per-tenant fairness, cancellation-safe permit release, and observability for active, waiting, rejected, and timed-out requests.

## Limitations and safety

This is a deterministic-workload microbenchmark using `asyncio.sleep`, not a model-provider load test. It does not model network variability, token streaming, provider rate limits, retries, multiple processes, CPU/memory pressure, or real request arrival patterns. It does not justify changing `ModelGateway`, API contracts, provider configuration, timeout semantics, or production defaults. No production SLO or safe concurrency value is proposed.

## References

- [Python 3.13 asyncio synchronization primitives](https://docs.python.org/3.13/library/asyncio-sync.html): semaphore acquisition, release, and non-thread-safe behavior.
- [Python 3.13 coroutines and tasks](https://docs.python.org/3.13/library/asyncio-task.html): `gather()` failure behavior, task cancellation, `TaskGroup`, and timeout semantics.
