# Model Gateway request and token budget research

## Question

The current `ModelGateway` validates one request and wraps the provider call in a per-request timeout. It has no shared concurrency, requests-per-time-window, or tokens-per-time-window accounting. The API contract bounds prompt characters and requested output tokens, but does not estimate provider-specific token usage. The provider protocol explicitly leaves provider-side limits to adapters.

The separate admission-control study (#1770) measures concurrency and queueing. This note examines the orthogonal quota dimensions: request rate and token rate.

## Prototype

`benchmarks/benchmark_model_gateway_token_budget.py` is a standard-library asyncio experiment. It runs the same seeded simultaneous burst through four configurations:

1. concurrency cap only;
2. request token bucket only;
3. estimated-token bucket only;
4. both rate buckets together.

The prototype uses a FIFO admission queue. A request starts only when it has a concurrency slot, one request token (if enabled), and enough estimated-token capacity (if enabled). Token buckets refill continuously and have explicit burst capacity. The benchmark reports peak active work, peak waiters, throughput, p50/p95 queue wait, and p50/p95 end-to-end latency.

Run:

```bash
python benchmarks/benchmark_model_gateway_token_budget.py
python benchmarks/benchmark_model_gateway_token_budget.py --requests 96 --seed 7 --concurrency 4
```

## Architectural findings

- Concurrency, request rate, and token rate are different controls. A semaphore alone does not enforce provider RPM/TPM quotas; a token bucket alone does not bound active sockets or expensive in-flight work.
- Request and token buckets need independent burst capacities. A provider may permit a short initial burst while enforcing a longer rolling average.
- Token admission requires a reservation estimate before dispatch. Prompt character count is not a token count; provider/model-specific tokenization or a conservative estimator is needed. `max_output_tokens` is a ceiling, not a prediction of actual usage.
- If actual usage is reported after completion, the system needs a documented reconciliation rule. Reserving estimated input plus maximum output is safe but can underutilize capacity; reserving a smaller estimate risks quota overshoot. Refunds and overage debits must be atomic with concurrent admissions.
- A FIFO queue is predictable but can cause head-of-line blocking when a large token reservation sits ahead of small requests. Skipping it improves utilization but can starve large requests. The policy is a product/operations choice, not a free optimization.
- A process-local limiter multiplies across worker processes and hosts. A provider-wide quota needs a shared coordinator or explicitly partitioned per-worker budgets. A local asyncio lock/semaphore is not a global quota.
- Queue capacity, queue-wait deadline, cancellation cleanup, retry amplification, provider 429/Retry-After handling, and distributed clock/lease behavior remain separate design requirements. This prototype intentionally does not claim to solve them.

## Adoption gates

Before any production limiter is considered:

1. identify provider/model-specific RPM, TPM, burst, and concurrency semantics from the provider contract;
2. decide whether quotas are per credential, model, organization, or endpoint;
3. choose token estimation and actual-usage reconciliation semantics;
4. specify bounded queue size, fairness/starvation policy, queue-wait deadline, and overload response;
5. make permit/reservation release cancellation-safe and account for provider tasks that outlive caller deadlines;
6. coordinate quota budgets across all workers/hosts or prove fixed budget partitioning;
7. test 429 responses, Retry-After, transient failures, retries, process restarts, and coordinator outages;
8. expose aggregate metrics without logging prompts, completions, credentials, or sensitive token payloads.

## Evidence limits

This is a synthetic local concurrency/rate-control mechanism experiment, not a provider benchmark, production traffic replay, network test, tokenization study, or SLO measurement. Estimated token counts are synthetic integers. The run uses one Python process and a simultaneous burst; it does not model multiple hosts, real provider quota windows, server-side usage reconciliation, 429 behavior, retries, or queue overload. Results must not be used to select production RPM/TPM/concurrency values.

No production runtime, API, schema, dependencies, tests, CI workflow, auth/ACL, or provider configuration is changed by this research.
