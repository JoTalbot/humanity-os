# Retry ambiguity in immutable SQLite backup publication

**Decision: close**

**Status:** research finding; no production behavior changed  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Decision rationale

Close this research item without changing production backup behavior. The prototype has established the caller-visible UNKNOWN state after a post-replacement directory-fsync failure and the duplicate-generation consequence of a blind retry. Do not add automatic retry or an idempotency-receipt protocol until a concrete production caller requires it and its retry horizon, operation identity, and durability contract are specified. Preserve the findings below as acceptance constraints for any future implementation.

## Question

What does a caller observe when backup publication raises after the manifest pointer has
already been replaced, and what happens if the caller retries the same logical request?

## Reproduced state transition

The current prototype publishes in this order:

1. Build and validate a unique SQLite generation.
2. fsync the generation file.
3. rename the generation into its final name and fsync the store directory.
4. write and fsync a temporary manifest.
5. atomically replace `CURRENT.json`.
6. fsync the store directory again.

If step 6 fails, the function raises even though step 5 has already made the new
manifest visible to readers. The exception therefore does not mean “not published”.

The focused regression `tests/test_sqlite_backup_retry_ambiguity.py` injects that
failure, confirms that readers observe the requested generation, then retries the
same source publication. The retry creates a second unique generation and replaces
the manifest again. The store retains the initial generation plus both attempt
generations. This is a deterministic fault-injection test; it is not a power-loss,
filesystem, or durability experiment.

## Caller-visible outcome contract

A publication API should not collapse all exceptions into a retryable failure. The
relevant outcomes are:

- **NOT_PUBLISHED:** failure is known to have occurred before manifest replacement.
  The old pointer remains authoritative; a retry may create a new attempt.
- **PUBLISHED:** the manifest replacement and required durability steps completed.
  The caller may acknowledge success.
- **UNKNOWN:** the pointer replacement may have happened, but the publisher cannot
  establish the required post-replacement durability/acknowledgement. Blind retry can
  duplicate work and may advance the pointer again.

The current function exposes only return-or-exception, so it cannot distinguish the
last two outcomes to its caller.

## Idempotency design constraints

A robust retry design needs a stable operation identity and a durable way to resolve it:

1. Bind an operation ID to an immutable request identity (for example, a caller
   request ID plus a source revision or captured input snapshot). Reusing the ID for
   different input must fail closed.
2. Persist the operation ID and request fingerprint with the publication result.
   A retry that finds the same completed operation returns its existing generation;
   a conflicting fingerprint is rejected.
3. Define what happens when a later publisher has advanced `CURRENT.json` before
   the earlier operation is retried. A single “last operation” field in the current
   manifest is insufficient to resolve arbitrarily delayed retries. A retained,
   durable operation-receipt ledger or an explicit UNKNOWN/conflict outcome is
   required.
4. Serialize or otherwise coordinate concurrent attempts for the same operation ID.
   A check-then-publish without a lock/CAS is racy across processes.
5. Retain receipts for at least the documented retry horizon. Receipt reclamation is
   a separate lifecycle problem and must not be coupled to generation deletion
   without a proven protocol.

A minimal conservative first step is to expose the ambiguous outcome and require
operator/caller reconciliation instead of automatic retry. If automatic retry becomes
a requirement, prototype a durable operation-receipt protocol separately, including
concurrent duplicate requests, delayed retries after a later publication, process
termination at each receipt/pointer boundary, and receipt-retention behavior.

## Safety boundary

- No production runtime, backup API, schema, or defaults were changed.
- No automatic retry, generation collection, or publisher serialization is proposed
  by this note.
- The test proves visible pointer advancement after an injected post-replacement
  fsync error; it does not prove what survives power loss.
- Exact durability depends on the supported OS/filesystem/storage stack and its
  fsync/rename guarantees.
