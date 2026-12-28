# Crash-boundary recovery matrix for immutable SQLite backup publication

**Decision: close**  
**Status:** research finding; no production behavior changed  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

What state is left at each publication boundary when a publisher stops before the
manifest pointer is replaced, and what can recovery safely infer without adding
new production behavior?

## Publication state matrix

| Interruption boundary | Expected visible state | Safe interpretation |
| --- | --- | --- |
| During SQLite copy / validation, before generation rename | Old manifest remains current; staging file may remain after abrupt process death | No new generation is published. A leftover staging file is not a candidate for restore. |
| After generation rename and directory fsync, before manifest replacement | Old manifest remains current; complete new generation is an orphan | The old generation remains authoritative. Orphan is not published merely because it is valid. |
| After manifest replacement, before final directory fsync | New manifest may be visible to live readers; crash durability is unknown | Outcome is UNKNOWN, not safely retryable or safely acknowledged. |
| After final directory fsync returns | New manifest and generation have completed the prototype's durability sequence | Publisher returns success, subject to the actual OS/filesystem/storage guarantees. |

The new fault-injection regression covers the second row: a failure immediately
before CURRENT.json replacement leaves the previous manifest byte-for-byte
unchanged, readers continue to open the previous generation, and the newly
completed generation remains on disk as an orphan.

## Recovery constraints

- CURRENT.json is the sole publication authority. Never infer publication by
  scanning for the newest filename, timestamp, UUID, or highest generation count.
- A valid orphan may represent an interrupted publication, a deliberately
  displaced concurrent publisher, or an artifact retained for diagnosis. It is
  not safe to promote automatically.
- A .staging file left by abrupt termination is incomplete or unverified until
  independently validated; the prototype has no recovery scanner or cleanup policy.
- The prototype deliberately does not delete or promote orphans. This preserves
  evidence and avoids deleting a generation that a caller may still hold by ID.
- The test injects a Python exception before pointer replacement. It does not
  simulate SIGKILL, kernel panic, power loss, torn writes, or filesystem cache
  loss, and therefore does not establish crash durability.


## Retry and concurrent-publisher contract

The prototype has no logical operation identifier and performs an unconditional
manifest replacement. Therefore a publisher error is not equivalent to
"nothing was published":

- If failure is known to occur before manifest replacement, the prior pointer
  remains authoritative; a later attempt is a new publication attempt, not a
  recovery promotion of the orphan.
- If manifest replacement may have happened but the final directory fsync did
  not return, the caller's outcome is UNKNOWN. A blind retry can create another
  immutable generation and advance CURRENT.json again. The first attempt may
  already be visible, even though its caller received an exception or process
  termination.
- Two concurrent publishers can each complete their own durability sequence
  and return success, while the single CURRENT.json pointer names only one of
  their generations. The current manifest identifies the visible winner, not
  the full history of successful callers; the losing generation remains an
  orphan and must not be treated as failed or automatically promoted.

### Cross-process characterization

The regression `tests/test_sqlite_backup_concurrent_publishers.py` now exercises
two independent Python processes. A filesystem rendezvous forces both publishers
to reach the atomic manifest-replacement boundary before either replacement is
allowed to proceed. Both child processes must exit successfully; the parent
then validates that CURRENT.json names one readable generation while both
immutable generation files remain present. This complements the existing
thread-level race test and demonstrates the single-pointer/dual-success
outcome across process boundaries on the CI host.

The experiment does not test kernel crashes, power loss, filesystem-specific
atomicity beyond the CI host, or a multi-host/network-filesystem deployment.
It also does not define which caller owns the losing generation or add ordering,
locking, compare-and-swap, idempotency, recovery, or cleanup semantics.

A future idempotent API would need an explicit logical operation identity and
durable outcome record, plus a defined serialization/compare-and-swap rule for
advancing the pointer. Reusing a caller-supplied operation ID must resolve to
the same recorded result rather than silently creating a second generation.
The operation record and pointer transition must themselves share a documented
atomicity and durability protocol; merely adding an ID to a transient request
or deriving identity from a mutable source pathname is insufficient. Until
such a protocol exists, callers should surface UNKNOWN to the caller/operator
and reconcile by reading the authoritative manifest; they must not claim that
the original request definitely failed, nor retry automatically.

## Disposition

Close this investigation as research only. Do not add automatic orphan promotion,
garbage collection, retries, locks, or production recovery behavior. Any future
recovery implementation requires an explicit durability contract and platform /
filesystem crash testing. The existing retry ambiguity and concurrent-publisher
findings remain separate constraints: a completed orphan is not necessarily an
unpublished logical request, and a later manifest winner does not identify which
caller should retain its returned generation.
