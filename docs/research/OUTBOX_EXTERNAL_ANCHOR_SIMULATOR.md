# External anti-rollback anchor simulator — research prototype

Decision: implement

## Scope

This module is a deterministic, in-memory state-machine model for the CAS and
idempotent-request rules in
`OUTBOX_EXTERNAL_ANTI_ROLLBACK_ANCHOR.md`. It is not a durable anchor, trust
authority, security boundary, or production integration.

## Modeled properties

- Per-operation identity is created once and cannot be silently replaced.
- State advances only when generation, attempt count, and chain head match the
  caller's expected tuple.
- Attempt count advances exactly one step and generation advances atomically.
- A stable request ID plus identical payload returns the original outcome,
  modeling retry after a lost response without a second increment.
- Reusing a request ID with a different payload is rejected.
- Stale writers and non-monotonic updates fail closed.
- A process-local reentrant lock serializes request deduplication, tuple
  comparison, state mutation, and request-result persistence as one transition.
  The competing-writer regression pauses one writer after its read and proves
  that a second writer cannot read the stale tuple before the first commits.

## Reproduction

```bash
pytest -q tests/test_outbox_external_anchor.py
```

## Explicit limitations

The simulator stores state in process memory. Its lock coordinates threads in
one process only; it does not coordinate multiple processes or hosts and does
not model durable CAS, disk durability, replication, quorum, TPM monotonic
counters, authenticated transport, access control, backup/restore, operator
compromise, or independent failure domains. The tests validate only the
abstract protocol state machine and its single-process concurrency behavior.
A production candidate still needs a selected authority and platform-specific
fault injection, including lost responses, competing writers across processes,
authority restart, restore/rollback, and access-control tests.
