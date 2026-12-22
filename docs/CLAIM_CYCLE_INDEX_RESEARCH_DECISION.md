# Claim cycle-check index: consolidated research decision

## Decision

Do not add the candidate covering index
`(source_claim_id, relation, workspace_id, target_claim_id)` to the production
claim-relations schema yet. Keep the current schema, transaction behavior, and
WAL defaults unchanged.

The candidate is promising for the recursive read path, but the available
evidence shows material write/storage costs and workload-sensitive contention
results. None of the probes exercises the complete application store,
authorization path, production graph distribution, or production SLOs.

## Evidence across the research series

| Research | Observation | Evidence boundary |
|---|---|---|
| PR #1105 — recursive query envelope | Candidate covering index reduced median recursive-query time by about 15–31% across synthetic chain, star, and binary-DAG cells (1k/10k/50k nodes). | Synthetic query-only timing; no write contention or storage cost in those timings. |
| PR #1114 — write cost | Candidate increased bulk append+commit median by 9.7% at 10k rows and 11.5% at 50k; candidate index added about 24% to fixture DB size. | File-backed synthetic inserts, not application transactions or production data. |
| PR #1120 — writer contention | Three-repeat runs showed near-flat throughput at one writer and improvements at 2/4/8 writers, but p99 slightly regressed at eight writers; candidate fixture DB was about 19–22% larger. | Synthetic BEGIN IMMEDIATE workload; source-equivalent reruns, not committed CLI execution or application/SLO validation. |
| PR #1134 — retained WAL footprint | One-repeat smoke showed larger candidate WAL and combined pre-checkpoint DB+WAL at both 1 and 2 writers. FULL checkpoint processed all reported frames and TRUNCATE reduced WAL to zero. | Four short smoke cases only; not sustained WAL pressure or a stable comparative estimate. |
| PR #991 — pinned snapshot/checkpoint coupling | A pinned read snapshot remained stable while writers committed; PASSIVE checkpoint could report busy=0 while checkpointed frames lagged; releasing the reader allowed TRUNCATE to complete. | Mechanism-level stdlib SQLite probe, not throughput or application-store validation. |

These results are not interchangeable: query latency, append cost, final DB
size, retained WAL footprint, and checkpoint progress are separate dimensions.
In particular, a zero SQLite checkpoint busy flag does not by itself prove
that every WAL frame was checkpointed; compare-wide read-snapshot lifetime can
change checkpoint progress.

## Architecture interpretation

The candidate index narrows the recursive depends_on lookup and can reduce
read work. It also adds a second access path that every relation insert must
maintain. The synthetic measurements consistently show a larger database and
the write-path measurements show a measurable cost. Contention results vary
with writer count and tail-latency percentile, so a single throughput win is
not sufficient evidence for a schema migration.

The WAL-footprint smoke is directionally consistent with the storage trade-off,
but it is too small to establish a production WAL multiplier. PR #991 covers
the distinct pinned-reader mechanism; it should not be conflated with the
retained-keeper measurement in PR #1134.

## Reconsideration gates

Before proposing production adoption, collect all of the following on the
same representative workload and compare baseline/candidate with randomized,
paired runs:

1. Execute the committed benchmark CLIs directly from a repository checkout
   and retain exact commands, interpreter/SQLite versions, and raw JSON.
2. Include representative graph depth, degree distribution, relation mix,
   workspace cardinality, and realistic read/write ratios.
3. Measure end-to-end application operations, including the real
   BEGIN IMMEDIATE transaction path and authorization predicates.
4. Report p50/p95/p99 latency, throughput, accepted/rejected counts, and
   database/index bytes; mark interrupted runs excluded with a reason.
5. Measure live DB+WAL bytes before checkpoint, FULL/PASSIVE checkpoint frame
   progress, TRUNCATE results, and a pinned-reader scenario under sustained
   load.
6. Run repository tests and exact-head CI for the final research implementation;
   separately require application-level correctness and SLO acceptance before
   any production schema proposal.

## Scope and safety

This is a research synthesis only. It does not change production schema,
runtime code, API behavior, authorization/workspace predicates, transaction
semantics, CI workflows, or WAL settings. It does not authorize a migration.
Agent 5 does not merge; integration remains with Agent 4 after the project's
required gates.
