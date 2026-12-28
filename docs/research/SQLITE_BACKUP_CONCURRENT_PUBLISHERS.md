# Concurrent SQLite backup publishers and last-writer semantics

**Decision: close**

**Status:** research finding; no production behavior changed  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Decision rationale

Close this research item without adding publisher coordination to the prototype or production runtime. The deterministic interleaving establishes the current last-atomic-replacement-wins behavior. No production requirement currently selects serialized publication or compare-and-swap semantics. Preserve the three alternatives below as an explicit design decision required before concurrent publication is supported as a stronger contract.

## Question

What happens when two independent publishers target the same generation store concurrently, and can both report success while only one generation is named by `CURRENT.json`?

## Reproduced behavior

The prototype gives each attempt a unique generation filename and atomically replaces the single mutable `CURRENT.json` pointer. It does not serialize publishers or compare the manifest version observed before publication.

The focused regression `tests/test_sqlite_backup_concurrent_publishers.py` uses two different source databases and a barrier immediately before both manifest replacements. Both publishers complete successfully and return distinct generation paths. The final manifest names exactly one of those generations; the other remains in the immutable generation set but is no longer current.

This is a deterministic interleaving test, not a filesystem crash or power-loss experiment. Atomic replacement prevents a torn manifest, but it does not provide a queue, compare-and-swap, invocation ordering, or a guarantee that the last-started publisher wins.

## Contract implications

- **Both calls can return success:** each publisher completed its own manifest replacement and post-replacement directory fsync in this experiment.
- **Only one generation is current:** `CURRENT.json` is a single-writer pointer, not a history or multi-head index.
- **Completion order is not a safe business ordering rule:** concurrent replacements race; callers must not infer that the last request started or the last future completed owns the pointer.
- **Older generations remain available:** the prototype does not collect generations, so a displaced successful publication remains addressable by its generation name.
- **Retry ambiguity compounds the race:** after an exception, a retry may race with a different successful publisher and move the pointer again. An idempotency receipt alone does not define ordering between distinct operations.

## Conservative design choices

Before production use, choose and document one of these semantics:

1. **Last atomic replacement wins:** explicitly accept nondeterministic winner selection; return the generation ID to each caller and require consumers that need a particular snapshot to open it by ID rather than rereading `CURRENT.json`.
2. **Serialized publishers:** hold a process-shared lock across publication, with a documented lock-file ownership, stale-lock, and crash-recovery protocol.
3. **Optimistic compare-and-swap:** publish only if the pointer still matches the version observed at the start; report a distinct conflict and leave the completed generation as an orphan for later reconciliation.

A Python in-process mutex is insufficient if more than one process can publish into the same store. A lock or CAS design must be tested across processes and supported filesystems. Do not add automatic generation deletion as part of this change: readers and callers may still depend on displaced generations.

## Safety boundary

- Research/test only; no production runtime, backup API, schema, or defaults changed.
- The experiment establishes pointer race semantics for the tested local filesystem interleaving only.
- It does not establish power-loss durability, network-filesystem behavior, or cross-platform lock guarantees.
