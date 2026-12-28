# Cross-process SQLite backup publisher race

**Decision: close**

**Status:** research finding; no production behavior changed  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

Does the last-atomic-replacement-wins result also hold when publishers are separate OS processes, rather than threads sharing one Python interpreter?

## Experiment

The focused regression `tests/test_sqlite_backup_multiprocess_publishers.py` starts two independent processes against the same generation store. Each process publishes a different valid SQLite source. A process-shared barrier pauses both immediately before replacing `CURRENT.json`, forcing the pointer replacements to overlap without relying on thread scheduling.

Both processes return successfully with distinct immutable generation paths. The final manifest names one of those paths, while the other successful generation remains on disk. This confirms that the observed last-replacement-wins behavior is not merely an artifact of the thread-based test or a process-local Python lock.

## Decision and implications

Close the investigation without adding a lock, compare-and-swap protocol, or production behavior. The prototype currently provides atomic pointer replacement, not cross-process publisher serialization or invocation ordering.

Before a production requirement can rely on stronger semantics, choose explicitly between:

1. **Last atomic replacement wins:** callers retain and use the generation ID returned by their own successful operation.
2. **Process-shared serialization:** define lock ownership, stale-lock recovery, and crash semantics.
3. **Optimistic conflict detection:** compare the observed pointer generation at publication time and return a distinct conflict when it changed.

A process-local mutex is insufficient for a shared store. A future lock/CAS design needs platform- and filesystem-specific validation, including process termination and stale-lock recovery. No generation cleanup is included; a displaced generation may still be referenced by a caller.

## Evidence limits

- The barrier creates a deterministic interleaving on the CI host's local filesystem; it is not a power-loss or storage-controller test.
- It does not establish behavior on network filesystems or guarantee identical semantics on every supported OS.
- The test proves both calls can report success while only one generation remains current; it does not establish a business ordering between them.
- Research/test only: no production runtime, backup API, schema, or defaults changed.
