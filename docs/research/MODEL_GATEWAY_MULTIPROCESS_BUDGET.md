# Research: multi-process model-provider concurrency budget

**Status:** research-only synthetic prototype; no production behavior is changed.

## Question

Does a provider concurrency limit stored in each ASGI worker protect a provider-wide quota when the application runs multiple worker processes?

## Finding

No. A process-local limit of **C** permits up to **W × C** concurrent provider calls across **W** independent workers. A shared semaphore can enforce one budget across processes on the same host, but it does not automatically coordinate separate hosts or replicas.

This extends the admission-control finding in `MODEL_GATEWAY_ADMISSION_CONTROL.md`: a process-local queue/semaphore bounds one worker, not the deployment-wide provider credential.

## Reproducible probe

Run:

```sh
python benchmarks/probe_model_gateway_multiprocess_budget.py \
  --workers 4 --requests-per-worker 32 \
  --local-capacity 4 --global-capacity 4 --service-ms 25
```

The dependency-free probe uses Python multiprocessing with the `spawn` start method. Each process runs an asyncio workload with a local semaphore. The second scenario adds a multiprocessing bounded semaphore shared by all workers. A process barrier aligns workload start; shared counters record observed deployment-wide active calls and completed requests.

## Observations

Two local smoke scenarios on Linux / Python 3.13:

| Workers | Requests per worker | Local cap | Shared cap | Process-local observed peak | Shared-budget observed peak |
|---:|---:|---:|---:|---:|---:|
| 4 | 24 | 4 | 4 | 16 | 4 |
| 3 | 16 | 3 | 2 | 9 | 2 |

Both scenarios completed every request, returned the shared active counter to zero, and satisfied the asserted concurrency bounds. The first scenario processed 96 requests per strategy; the second processed 48. Process startup dominated these short synthetic wall times, so elapsed times are intentionally not used to claim a throughput advantage.

The measured peaks match the expected multiplication: `workers × local_capacity`. The shared semaphore holds the observed peak to its configured global capacity across the participating local processes.

## Architecture implications

1. A per-instance `asyncio.Semaphore` or bounded queue is a **per-process** guard. Document and configure it as such; do not call it a global provider quota.
2. If the deployment runs multiple workers on one host, a shared inter-process primitive can coordinate those workers, subject to lifecycle and crash semantics.
3. Across hosts/replicas, use provider-side quota enforcement or a deliberately designed distributed coordinator/lease service. A local multiprocessing semaphore cannot provide that guarantee.
4. Define the scope of the budget explicitly: provider, credential, model, tenant, or some combination. A single global cap can unnecessarily couple unrelated credentials/models.
5. A distributed coordinator introduces its own requirements: atomic acquire/release, expiry or lease recovery after worker death, bounded waiting, fairness, observability, and fail-closed behavior when coordination is unavailable.
6. Keep request deadlines, provider transport timeouts, cancellation ownership, and capacity accounting separate. A caller timing out must not release capacity while provider work is still active.

## Evidence boundary

This is a synthetic local-process experiment, not an ASGI server benchmark. It does not invoke `ModelGateway`, FastAPI, real provider SDKs, network I/O, multiple hosts, Redis/database coordination, worker crashes while holding permits, or distributed lease expiry. It does not measure RSS or production throughput. No production runtime, API, schema, auth/ACL, dependencies, CI workflow, or provider defaults are changed.

The shared semaphore is only a same-host demonstration. It is not a recommended production distributed-lock implementation.
