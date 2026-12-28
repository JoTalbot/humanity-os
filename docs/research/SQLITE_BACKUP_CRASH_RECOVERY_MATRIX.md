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

## Disposition

Close this investigation as research only. Do not add automatic orphan promotion,
garbage collection, retries, locks, or production recovery behavior. Any future
recovery implementation requires an explicit durability contract and platform /
filesystem crash testing. The existing retry ambiguity and concurrent-publisher
findings remain separate constraints: a completed orphan is not necessarily an
unpublished logical request, and a later manifest winner does not identify which
caller should retain its returned generation.
