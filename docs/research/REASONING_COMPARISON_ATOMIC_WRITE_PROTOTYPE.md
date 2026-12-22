# Research prototype: atomic persistence for reasoning comparisons

**Date:** 2026-12-22  
**Owner:** Agent 5  
**Status:** standalone SQLite transaction proof; not integrated into ReasoningEngine

## Question

Can the proposed batch boundary guarantee that a failure while writing provenance metadata cannot leave component reasoning runs committed without their matching authorship rows?

## Prototype

Run:

```bash
python benchmarks/prototype_reasoning_compare_atomic_write.py
```

The fixture creates minimal `reasoning_runs` and `resource_authorship` tables with a foreign key. It injects an abort on the second authorship insert, after that component payload row has been inserted, and executes all writes in one SQLite transaction. The expected result is zero payload and zero authorship rows after rollback. It then removes the injected fault and checks that a successful three-run batch commits three payload rows and three authorship rows.

Expected output begins:

```
PASS: injected mid-batch failure leaves zero rows; successful batch commits payload and authorship together
```

## Findings

- The storage-level all-or-none primitive is straightforward: one connection, one explicit transaction, payload plus authorship inserts, one commit.
- The transaction must include provenance rows. A payload-only transaction followed by separate authorship writes does not meet the invariant.
- Build/traversal should happen before opening the write transaction; keep the writer lock limited to deterministic inserts and avoid holding it during graph traversal.
- This prototype demonstrates SQLite transaction semantics only. It does not reproduce the production `ReasoningEngine.compare()` partial-write path, exercise production triggers/schema migrations, or establish API-level correctness or performance.
- It does not address read-snapshot consistency. PR #651/#670 cover that distinct research track; atomic write and consistent reads are separate guarantees.

## Production design gates

1. Extract a side-effect-free run builder from `ReasoningEngine.run()`; preserve the public single-run behavior through the same builder plus a one-item persistence helper.
2. Have `compare()` build every run and the comparison response before persistence.
3. Persist all `reasoning_runs` and `resource_authorship` rows through one connection and transaction; any exception rolls back both tables.
4. Preserve workspace ID, principal/actor attribution, visibility, timestamps, append-only triggers, and existing response shape.
5. Add fault injection at the second run payload insert and second authorship insert; assert both tables are unchanged after failure.
6. Add successful 2–10 root tests and verify one-to-one authorship coverage.
7. Add workspace/principal isolation assertions and single-run parity tests.
8. Only after differential tests should this become runtime code; exact-head CI and independent review remain required.

## Validation record

- Executed the exact script content fetched from PR #934 HEAD `dfcce786ddaa178bf2a6bc7604aafc0360729080` in an isolated Python runtime; it exited successfully and printed the expected `PASS` line.
- GitHub Actions lookup for that exact HEAD with event `pull_request` returned no workflow runs. This is not an exact-head CI success; repository CI does not currently provide a run for this research-only branch.

## Evidence boundary

This is a deterministic SQLite semantics experiment, not a production benchmark. No latency, throughput, memory, concurrency, or production-readiness claim is made. Runtime code, API behavior, authorization, workspace isolation, fail-closed policy, and append-only triggers are unchanged.
