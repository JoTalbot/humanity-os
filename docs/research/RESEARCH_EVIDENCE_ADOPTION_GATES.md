# Research evidence adoption gates

## Purpose

This note consolidates the limits and next validation steps already recorded in the
research notes for answer-context selection, lexical ranking, SQLite WAL behavior,
and claim-neighborhood visibility. It adds no new benchmark measurements and does
not replace the individual probe reports.

The recurring risk is treating a useful synthetic result as if it were evidence
of production relevance, latency, capacity, or safety. Those are different claims
and require different evidence.

## Evidence classes

| Class | What it establishes | What it does not establish |
|---|---|---|
| Source audit | A code path, ordering rule, cap, predicate, or bound exists on a named commit. | Frequency in real workloads, user impact, latency, or correctness outside inspected paths. |
| Algorithmic/structural model | A deterministic consequence of stated inputs and selection rules. | Real retrieval quality, real data distribution, or application behavior. |
| Synthetic SQLite/Python probe | Behavior and timings for the fixture, runtime, SQLite build, and host used. | Production p50/p95, throughput, capacity, or a generally faster design. |
| Repository validation | The checked-in command/tests pass on an exact commit. | Production correctness or performance unless the test environment represents it. |
| Production-shaped validation | The exact application path, migrated schema, ACLs, concurrency, and representative data behave as required. | Broad generalization beyond the measured workload and deployment envelope. |

Every reported result should identify its class, base commit, fixture, runtime,
repeat count, assertions, and unmeasured dimensions. If a checked-in script was
not run directly, describe the work as an equivalent harness reproduction, not
as execution of the script.

## Consolidated findings and next gates

### Answer-context candidate fairness

The current source path retrieves a fixed candidate window before applying the
per-document cap. The synthetic skew fixture demonstrates that a newest document
can consume the whole window, leaving older matching documents invisible to the
builder. This is a structural starvation demonstration, not proof that real
workspaces exhibit the distribution.

Before changing candidate selection:
- use the same candidate window and same workspace/authorship predicates for
  every compared strategy;
- assert exact deterministic order, per-document caps, max-chunk limits, and
  source hash/offset preservation;
- measure rows examined and query cost, not only selected-context diversity;
- include recency ties, many small documents, one dominant document, and mixed
  incoming/outgoing/private visibility cases;
- evaluate on an owner-approved, privacy-safe query/corpus set before claiming
  relevance gains.

### Whole-chunk context budget

The API accepts a lower context budget than the maximum document chunk size.
Because the builder preserves complete chunks, a valid small budget can select
zero sources even when matches exist. This follows the whole-chunk integrity
contract and is not evidence of a retrieval miss.

Before changing the contract:
- add tests using actual chunker output at the minimum accepted budget;
- cover newline-aware and overlap boundaries, and mixed chunk sizes;
- distinguish "no matching candidate" from "no complete chunk fits budget";
- do not silently truncate excerpts unless citation ranges and source
  verification are redesigned together.

### Lexical ranking

The adversarial synthetic ranking fixture shows a large difference between
all-terms-plus-recency and a BM25 prototype. The fixture is intentionally
constructed to expose a failure mode; its scores are not estimates of real
query quality. The current prototype also uses a different candidate scope,
which must be normalized before a fair comparison.

Before considering a ranking change:
- assemble a privacy-safe, owner-approved judged set with Ukrainian and English,
  short and long queries, identifiers, multi-concept queries, and common terms;
- use identical candidate windows, tokenization assumptions, and ACL filtering;
- report Recall@k, MRR, nDCG, latency, candidate counts, and zero-result rates;
- test keyword stuffing, Unicode/casefold edge cases, and private/shared
  workspace isolation;
- retain exact source IDs, hashes, offsets, and post-generation verification.

### Claim-neighborhood visibility query

The latest R14 fixture includes relation authorship plus both endpoint visibility
predicates and checks exact ordered-ID equality between the current OR-shaped
query and a split-query candidate. The in-memory timings are diagnostic only.
They do not establish that a production database will benefit from the split.

Before a query/index change:
- run against the exact migrated production schema and indexes;
- preserve relation authorship and both endpoint predicates inside each branch
  before its limit;
- cover incoming/outgoing skew, timestamp ties, missing relation authorship,
  missing endpoint authorship, private endpoints, and multiple workspaces;
- inspect EXPLAIN QUERY PLAN and PRAGMA optimize behavior on representative data;
- measure read latency, write amplification, database size, and concurrent
  request behavior under WAL;
- require exact ordered result parity and fail-closed ACL regression tests.

### SQLite WAL reader contention

The pinned-reader probe demonstrates checkpoint progress can be constrained by
an old read snapshot, while a subsequent checkpoint can complete after release.
WAL file size alone is not a reliable proxy for checkpoint progress, and the
sample commit timings did not establish a stable latency direction.

Before operational policy changes:
- exercise the actual application connection and transaction lifetimes;
- include multiple processes, concurrent reads/writes, backup activity, and
  realistic database sizes;
- record checkpoint tuples, WAL bytes, commit distributions, and reader age;
- do not infer a need to change journal mode, synchronous mode, or checkpoint
  policy from this single-process fixture.

## Decision ladder

1. **Keep current behavior** when only source audit or synthetic evidence exists.
2. **Prototype behind an explicit research boundary** when structural evidence
   shows a plausible limitation and semantics can be asserted exactly.
3. **Run repository validation** on the exact branch head, including focused
   tests, lint, package checks, and CI.
4. **Run production-shaped evaluation** with representative data, full ACL
   predicates, realistic concurrency, and measured resource costs.
5. **Consider adoption only after review** confirms semantic parity, security
   invariants, operational benefit, and a documented rollback path.

A faster synthetic query is not automatically a better product. A higher
synthetic relevance score is not a relevance result. A bounded response is not
necessarily bounded database work. These distinctions should remain explicit
in PR descriptions and release-readiness claims.

## Scope

Research synthesis only. No runtime, API, schema, tests, dependencies,
authentication/authorization policy, CI workflow, or production configuration
is changed. This note does not recommend adopting any candidate optimization.
