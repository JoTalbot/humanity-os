# Research portfolio map — 2026-12-24 (fresh-main refresh)

## Purpose

This inventory prevents Agent 5 research batches from repeatedly measuring the same subsystem while earlier prototypes remain open. It is a snapshot of GitHub metadata and the current research-document tree, not a quality judgment or a claim that every listed experiment is complete.

## Snapshot

- Base: `main` at `cd668a87f0c2cfdb04477cdc11ed6674d1278c41`.
- Exhaustive open-pull-request pagination: 399 open PRs across four pages; 119 have head branches starting `agent-5/` (78 draft, 41 non-draft).
- Research notes under `docs/research/`: 11.
- PR #1955 (R18 nested reasoning-context mutation probe) is merged and therefore excluded from the open-PR count.
- PR #1961 (this portfolio map) is included in the 119 open Agent 5 PRs.
- Counts describe GitHub state only. They do not imply that any PR is CI-green, independently reviewed, current-base, mergeable, accepted, or production-ready.

## Active research clusters and non-overlap gates

| Cluster | Representative open PRs | Questions already covered | Next useful evidence, not another synthetic timing table |
|---|---|---|---|
| Document retrieval / FTS | #1959, #1954, #1738, #1710, #1702, #1691, #1670, #1544, #1541 | Scan cost, trigram candidates, casefold/Unicode recall, selectivity, adaptive selection, candidate-window starvation | One exact-current-main equivalence suite over real DocumentStore fixtures: tokenization, casefold, punctuation, Unicode, deterministic ordering, pagination, workspace/authorship filtering, and no false negatives. Resolve the known #1959 term-extraction correctness finding before interpreting its timings. |
| Answer-context / reasoning | #1952, #1936, #1948, #1844, #1909, #1809, #1831 | Candidate starvation, category retention, context/window budgets, JSON byte envelope, packing and citation locator propagation | Joint evaluation across source recall, document diversity, truncation, serialized UTF-8 bytes, deterministic tie-breaking, and final provider prompt bound. Do not optimize one budget dimension in isolation. |
| Upload / parser / ASGI resource envelope | #1941, #1735, #1726, #1714, #1785, #1777, #1755, #1617, #1601 | File-backed ingress, body residency, process RSS, admission/cancellation, response retention/backpressure, spooling | Real ASGI + multi-worker fault/load matrix with slow clients, disconnects, parser cancellation, process-tree RSS/PSS, temp-disk quotas, and integrity checks. Synthetic in-process probes cannot establish deployment capacity. |
| SQLite / Agent Runtime contention and durability | #1903, #1895, #1889, #1874, #1866, #1834, #1798, #1754, #1554, #1518, #1516, #1509 | Lock waits, heartbeat/lease expiry, planner skew, restore crash windows, WAL/backup interaction, writer contention | Reproducible multi-process fault matrix on the supported SQLite/runtime configuration with transaction/state invariants, checkpoint tuples, recovery outcomes, and crash injection. |
| Claim graph / evidence lineage | #1925, #1916, #1870, #1045, #1036, #1019, #998, #947 | Lineage expansion, high-degree neighborhood recall, bounded DAG complexity, index/read-session designs | Exact result parity and bounded work against migrated schema fixtures with missing authorship rows, private endpoints, cycles, adversarial degree distributions, and concurrent writers. |
| OCR / text fidelity | #1886, #1882 | Page aggregation bias and code-point versus grapheme CER | Versioned multilingual corpus with per-page/document reporting; separate OCR quality from normalization and grapheme segmentation. |
| Backup / restore | #1878, #1866, #1834, #1798, #1518, #1509, #1506 | Verification memory, restore crash windows, WAL interaction, streaming resource scaling, writer contention | Cross-process crash injection and post-restore integrity checks against documented supported filesystems and WAL modes. |

Representative PRs may belong to multiple clusters. PR numbers are navigation aids, not acceptance signals.

## Portfolio risks

1. **Open-PR accumulation:** 119 Agent 5 PRs remain open. The previous snapshot's count of 48 was incomplete because it counted only the first 100-item API page. New near-duplicate experiments should be paused while the portfolio is triaged.
2. **Synthetic-to-production gap:** isolated probes are useful for mechanism discovery, but their timings are not latency, capacity, reliability, or user-impact evidence.
3. **Freshness drift:** source-level findings can become stale as security, feature, and integration changes alter SQL, request shapes, and runtime boundaries.
4. **Overlapping evidence:** retrieval, answer-context, SQLite, upload/parser, and backup topics contain many adjacent PRs. Consolidate assumptions and acceptance criteria before adding another benchmark.
5. **Validation debt:** an open PR, non-draft state, or local synthetic pass is not a substitute for exact-head CI, independent review, current-main reconciliation, and owner acceptance.

## Recommended operating gates

For each existing research PR, record these independently:

- **Source freshness:** exact base SHA and whether the audited implementation still matches current `main`.
- **Reproducibility:** checked-in command, interpreter/runtime versions, deterministic assertions, and whether the command was actually executed.
- **Validation:** exact-head CI result, lint/package/test coverage, and independent review. Missing evidence remains pending.
- **External validity:** label synthetic, local integration, multi-process, and production observations separately.
- **Adoption:** runtime changes require an owner-confirmed contract, focused regression tests, parity evidence, and normal integration/security gates.

## Recommended next action

Do not start another overlapping retrieval, reasoning-context, upload, SQLite, graph, or backup benchmark while 119 Agent 5 PRs are open. Prioritize a PR-by-PR triage queue: first correctness blockers, then stale-base branches, then exact-head CI/review gaps, and finally consolidate superseded duplicates. This portfolio map itself does not close or modify any other PR.

## Scope and limitations

This report was generated from paginated GitHub open-PR metadata, `BOARD.md`, `SPACES.md`, and the recursive `main` tree on 2026-12-24. It does not inspect every PR diff or execute the listed probes. It makes no claims about production performance, security acceptance, or release readiness. Refresh the inventory before using it as a current queue.
