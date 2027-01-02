# Outbox retry horizon: durable deadline and clock uncertainty

Status: research-only policy model. This note and its probe do not enable an Outbox dispatcher, provider adapter, replay, or external delivery.

## Why this gap matters

The provider capability matrix defines a conservative automatic-retry deadline from the first submission time, the endpoint's minimum guaranteed idempotency retention, and a safety margin. That formula is only safe if the timestamp survives restarts and worker clock differences cannot make an expired key look young.

A process-local monotonic clock is appropriate for measuring an in-process timeout, but it cannot be the sole persisted retry deadline: its origin is process/boot-specific and it does not survive restart. A wall-clock timestamp is durable and comparable across workers, but can jump forward or backward and can differ between hosts.

## Proposed durable evidence

For each immutable Outbox operation, persist:

- `first_submission_at_utc`: allocated and committed before the first network attempt. Recording it before send is intentionally conservative: a crash before transmission consumes some of the retention budget rather than extending it.
- `automatic_retry_deadline_utc`: immutable deadline, no later than `first_submission_at_utc + retention_lower_bound - safety_margin - max_clock_skew`. The skew subtraction protects against the submitting host's clock being ahead of true UTC.
- `last_observed_utc`: durable high-water mark updated transactionally when evaluating or scheduling a retry. This value is mandatory; missing evidence must stop automatic retries.
- `max_clock_skew`: an explicit, operationally bounded clock-error assumption for the worker fleet.
- Exact capability provenance: provider, API version, endpoint, account/merchant, region, side-effect type, documented retention lower bound, safety margin, source/version, and verification state.

A capability that supplies only an upper bound (for example, “up to N days”), or has no bounded clock uncertainty, cannot authorize automatic retry after an ambiguous result.

## Conservative decision rule

Let:

- `D` be the persisted retry deadline;
- `N` be the worker's current timezone-aware UTC wall-clock reading;
- `H` be the mandatory persisted maximum previously observed UTC reading;
- `S` be the maximum permitted worker clock skew;
- `R` be the endpoint's minimum guaranteed idempotency retention;
- `M` be the explicit safety margin.

The submitting host may have been ahead of true UTC by `S`, so the earliest possible true submission instant is `first_submission_at_utc - S`. Persist a deadline no later than:

`D <= first_submission_at_utc + R - M - S`.

At retry time, the retrying host may be behind true UTC by `S`. Compute `effective_now_upper_bound = max(N, H) + S`. Permit an automatic retry only when all capability and identity evidence is present, the persisted deadline satisfies the skew-adjusted provider horizon, no clock rollback exceeds the configured bound, and `effective_now_upper_bound < D`.

Both ends of the clock uncertainty matter: subtract `S` once when deriving the immutable deadline from the first-submission timestamp, and add `S` when bounding the current time. Do not treat the latter as a substitute for the former.

Fail closed when the deadline, capability, or high-water mark is missing; timestamps are naive or invalid; retention does not exceed the combined safety margin and skew bound; the stored deadline exceeds the skew-adjusted capability horizon; or the clock moves backward beyond its bound. A forward jump may stop retries early; that is an availability cost, not a duplicate-side-effect risk.

The high-water mark must be shared and durable across workers. A process-local cache is insufficient. The production implementation must update/read it under the same coordination discipline as the retry claim, and must never lower it.

## Clock-domain rules

1. Use monotonic time for local sleeps, request timeouts, and lease elapsed-time calculations within one boot/process.
2. Use persisted UTC instants plus an explicit clock-skew bound for cross-process, restart-surviving provider retention.
3. Do not convert a monotonic timestamp into a durable UTC deadline by assuming a stable origin.
4. If a host's clock health cannot be bounded, disable ambiguous automatic retries on that host.
5. If capability evidence is tightened (shorter retention, narrower region/account scope), move the persisted deadline earlier; never extend an existing operation's deadline.
6. Keep the original receiver key and operation version after expiry for reconciliation. Expiry stops automatic sends; it does not erase identity or prove remote failure.

## Prototype

`benchmarks/probe_outbox_retry_clock.py` is a standard-library-only decision model. It exercises thirteen deterministic cases, including missing high-water evidence, maximum positive submission-clock skew, a deadline beyond the skew-adjusted provider horizon, normal in-window retry, conservative expiry boundary, unknown retention, missing deadline, excessive backward clock jump, forward clock jump, naive timestamp, and invalid negative clock-skew/safety-margin configuration.

Run with `python benchmarks/probe_outbox_retry_clock.py`. The probe is not wired into the application and does not model SQLite transaction races, NTP/VM clock behavior, provider requests, or a real worker fleet.

## Required implementation acceptance

Before this policy can be used by a real adapter:

1. Persist the operation identity, first-submission timestamp, capability snapshot, and skew-adjusted retry deadline atomically before the first send.
2. Prove across independent processes that the high-water mark never decreases and that claim-vs-deadline evaluation is serialized.
3. Inject forward/backward wall-clock steps, host skew at both configured bounds, reboot, and stale-worker scenarios.
4. Prove a retry is denied at and after the conservative boundary, including when a worker's clock is behind.
5. Tighten a capability record after an operation is created and prove the deadline can move earlier but never later.
6. Verify that expiry leaves the operation `unknown` when delivery is ambiguous; it must not rotate the key, mark failure, or silently create a new operation.
7. Run the tests against the real candidate store and exact adapter configuration, not only this pure model.

## Evidence and limits

- The provider matrix is documentation-backed, not sandbox-verified.
- The original prototype was executed locally and its ten deterministic assertions passed; the missing-high-water and skew-boundary regressions are included in this assist branch and require exact-head CI validation.
- No repository checkout, repository pytest/Ruff, SQLite multi-process test, provider sandbox/live call, load benchmark, runtime, or delivery was performed.
- No production source, schema, tests, workflow, Issue, access policy, deployment, release, or `main` branch is changed by this research.
- Agent 5 does not merge.
