# SQLite generation-counter exhaustion — research note

## Finding
SQLite stores signed 64-bit integers, but arithmetic that exceeds the signed
integer range is promoted to `REAL`. A table declaration such as
`generation INTEGER NOT NULL CHECK (generation >= 0)` does not prevent this:
`MAX_INT + 1` is positive and can satisfy the check after numeric promotion.
A caller that subsequently converts the value back to `int` may silently lose
precision rather than detect exhaustion.

The admission-audit generation prototype increments its counter in the same
transaction as ledger mutations. That is the correct serialization boundary,
but the increment itself must also preserve the integer-domain invariant.

## Fail-closed rule

- Treat the counter domain as `[0, 2^63 - 1]` and reject advancement at the
  maximum before mutating ledger rows.
- Perform the guarded increment in SQL with `generation < 2^63 - 1`, requiring
  exactly one affected row.
- Verify the resulting SQLite storage class is `integer`; malformed, missing,
  negative, or promoted values deny the operation.
- Keep the guarded increment and ledger mutation in the same transaction so
  exhaustion rolls back the whole operation.
- Never reset or wrap the counter. Recovery requires an explicit migration
  with a new epoch/namespace and a fresh audit, not silent reuse of old tokens.

## Probe

`benchmarks/probe_sqlite_generation_overflow.py` demonstrates the unchecked
promotion and a guarded helper. `tests/test_sqlite_generation_overflow.py`
covers promotion, exhaustion without mutation, the final safe increment,
missing/negative counters, and malformed REAL/TEXT/NULL storage classes.

Run:

    python -m benchmarks.probe_sqlite_generation_overflow
    pytest -q tests/test_sqlite_generation_overflow.py

## Scope and limitations

This is a research probe, not a production patch. It does not alter the
existing quota, reservation, audit, scheduler, API, or authorization paths.
The helper's caller must still place its work in a transaction and roll back
on `GenerationExhausted`; the prototype does not provide an epoch migration
or a durable recovery protocol. Exact-head CI and integration review remain
required before any production adoption.
