# Aggregate upload spool admission prototype

**Status:** research-only, process-local prototype; not wired into the HTTP route.

## Research question

The ASGI spool lifecycle probe establishes per-upload cleanup, but cleanup alone does not bound aggregate temporary-disk use. If several uploads spool concurrently, what minimal admission primitive can cap the sum of their staged payload bytes while releasing capacity after success, rejection, failure, or cooperative cancellation?

## Prototype

- `research_prototypes/upload_spool_budget.py` provides one `UploadSpoolBudget` shared by upload tasks in a single process/event loop.
- `budgeted_staged_upload()` wraps the existing staged-file lifecycle model.
- Each byte chunk is reserved against the aggregate budget before it is written.
- A per-upload maximum remains independent of the aggregate budget.
- If aggregate capacity is exhausted, the upload fails closed with `SpoolBudgetExceeded`; the underlying staging context removes its partial file.
- The lease releases all bytes on normal exit, input/type/size failure, downstream exception, or cooperative task cancellation.

## Invariants exercised

The focused tests cover:
1. Exact byte accounting and release after success.
2. Two overlapping uploads sharing one budget; the second is rejected without disturbing the first reservation.
3. Cancellation after partial data has been staged.
4. Per-upload limit rejection.
5. Invalid chunk rejection after a valid prefix.
6. Invalid budget configuration.

Reproduce with:

```sh
pytest -q tests/test_upload_spool_budget_probe.py
```

## Scope and limits

This is deliberately a small process-local admission primitive, not a production quota service:

- The cap applies only to callers sharing the same in-memory budget instance. Separate Uvicorn workers each have independent budgets; aggregate host usage can therefore multiply by worker count.
- It counts payload bytes reserved for active uploads, not filesystem metadata, pre-existing files, other applications, parser scratch files, or disk blocks consumed by filesystem allocation.
- It does not persist reservations across process crashes. Orphan-file cleanup after `SIGKILL` or power loss remains a separate requirement.
- It does not provide fairness, queueing, a wait deadline, rate limiting, minimum upload progress, or cross-host coordination.
- It assumes the spool directory is private to the service. It is not a defense against an attacker who can mutate that directory.
- It does not benchmark throughput, fsync cost, disk exhaustion, RSS, or multi-worker contention.

## Operational interpretation

A per-process byte budget is useful only as one layer. A deployment-level disk bound also needs a private dedicated filesystem or quota, worker-count-aware sizing, startup/periodic orphan reconciliation, free-space monitoring, and request admission/time limits. If a strict cross-worker cap is required, it needs a shared coordination primitive with crash-safe lease expiry and a deployment topology that supports it; a process-local `asyncio.Lock` is not sufficient.

No production upload behavior, request contract, parser interface, schema, or deployment configuration is changed by this prototype.
