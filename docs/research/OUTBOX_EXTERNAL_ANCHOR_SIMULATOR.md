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

## Reproduction

```bash
pytest -q tests/test_outbox_external_anchor.py
```

## Explicit limitations

The simulator stores state in process memory. It does not model disk durability,
replication, quorum, TPM monotonic counters, authenticated transport, access
control, backup/restore, operator compromise, or independent failure domains.
The tests validate only the abstract protocol state machine. A production
candidate still needs a selected authority and platform-specific fault
injection, including lost responses, competing writers, authority restart,
restore/rollback, and access-control tests.
