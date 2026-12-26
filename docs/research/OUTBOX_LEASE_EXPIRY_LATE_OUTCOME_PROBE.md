# Outbox lease expiry versus late outcome reconciliation

Status: research-only SQLite state-machine probe. This is not the production Outbox store, a provider contract, or permission to enable dispatch.

## Question

When a worker's lease expires while a remote request may already have been sent, can a late authenticated result safely reconcile the original attempt without allowing a second attempt or a stale worker to overwrite a replacement attempt?

The conservative answer is:

- Lease expiry is not proof that the request was not sent.
- An expired potentially-sent attempt becomes `unknown`, not `pending`.
- A late result may resolve `unknown` only when it is bound to the same immutable attempt ID and claim token.
- A new attempt is permitted only after a separately trusted, definitive not-sent attestation has atomically closed the old attempt. The old attempt's late result must then be rejected.
- A result for a superseded attempt must never mutate the current operation.

## Probe model

`benchmarks/probe_outbox_expiry_late_outcome.py` uses disposable SQLite tables for operations, immutable attempt identities, and events protected by SQLite triggers that reject UPDATE and DELETE. It exercises:

1. Lease expiry followed by a late success for the same attempt. The operation moves `claimed -> unknown -> delivered`; no second claim is possible.
2. A separately trusted definitive not-sent attestation. The first attempt closes as `not_sent`, a new attempt may be claimed, and a late result from the old attempt is rejected. Only the current attempt can deliver.
3. Independent-process race between lease expiry and recording a late success. Both paths use `BEGIN IMMEDIATE`; whichever transaction serializes first, the durable result must be `delivered` for the original attempt. Expiry may create an intermediate `unknown` event, but cannot create a retryable state.
4. Forced-hang cleanup regression. A spawned non-cooperative child is terminated with a bounded TERM grace, escalated to KILL, and reaped. The race itself uses one monotonic deadline across both child joins and result reads, one-way per-worker Pipes (no Queue feeder thread), and `finally` cleanup for every successfully started child.
5. Event immutability regression. UPDATE and DELETE attempts against the events table are rejected by schema triggers and leave the event count unchanged.

The race asserts complete operation, attempt, event, and SQLite integrity snapshots. It does not model network I/O, provider authentication, the production store, capability evidence, crash recovery, or real delivery.

## Why the fence matters

A lease token alone is not enough if the operation can be reclaimed after expiry: the system must retain immutable attempt identity and distinguish an ambiguous old attempt from a proven-not-sent attempt. The current attempt pointer plus attempt-scoped token check in this probe demonstrates the minimum compare-and-set shape. A production implementation must additionally bind workspace, operation version, provider/account/region/endpoint scope, idempotency key, authorization revision, and audit event in the same real-store transaction.

Do not treat an expired lease as permission to retry. A late authenticated result is reconciliation evidence, not a new dispatch authorization.

## Required production acceptance

Run against the real Outbox store with independent database connections and processes:

| Case | Required durable result |
| --- | --- |
| Outcome commits before expiry | Operation and original attempt are delivered; expiry is a no-op |
| Expiry commits before outcome | Operation becomes unknown, then same attempt reconciles to delivered/failed |
| Expired attempt has no result | Remains unknown; no new claim |
| Definitive not-sent proof commits before replacement claim | Old attempt closes; new attempt may be created |
| Old attempt result arrives after replacement claim | Rejected and audited; replacement attempt unchanged |
| Wrong token, attempt, workspace, or operation version | Rejected with no state/event mutation |
| Duplicate late outcome | Idempotent; exactly one terminal event |
| Crash between receiver commit and local outcome commit | Unknown until receiver lookup; no blind replay |

Every rejected transition must leave no partial state or event. Every accepted transition must assert the full operation/attempt/event snapshot. Provider-specific evidence must establish what counts as definitive not-sent; a timeout, connection reset, or missing response is not sufficient.

## Interpretation and boundary

This is a small single-host SQLite concurrency experiment. It can falsify the transition protocol represented here, but passing does not establish production throughput, fairness, provider idempotency, receiver lookup, authorization correctness, or operational safety. The only safe conclusion is the state-machine invariant above.

No production source, schema, API, worker, scheduler, credentials, provider, delivery setting, workflow, deployment, release, or `main` was changed. No provider call or external delivery was performed.