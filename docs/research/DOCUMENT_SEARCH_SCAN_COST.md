# Document search scan-cost probe

## Question

The current `DocumentStore.search()` walks chunks in document-recency order, applies `casefold()` and all-term substring checks in Python, and stops after collecting the requested limit. How does this shape behave under common, medium, and rare term distributions, and does moving the same ASCII substring predicates into SQLite help uniformly?

## Source audit

Audited `src/humanity_os/documents.py` on main HEAD `6f45899139589f13dc188138f2ba256b7682bcff`.

The current search path:

1. extracts at most 12 terms with `[\w-]{2,}` and `casefold()`;
2. selects workspace-scoped chunks joined to documents, ordered by `documents.created_at DESC, document_chunks.ordinal ASC`;
3. streams rows to Python, casefolds each excerpt, and checks that every term occurs in the same chunk;
4. stops when it has collected the requested number of matches (limit 1–50).

The query includes document and chunk authorship visibility predicates when the registry exists. This probe deliberately does not model those ACL predicates.

## Probe

Run:

```bash
python benchmarks/probe_document_search_scan_cost.py
```

Defaults create 20,000 deterministic synthetic chunks (200 documents × 100 chunks) in in-memory SQLite. Three query distributions are compared: common terms, a medium-frequency term, and a rare conjunction. The baseline mirrors the ordered Python post-filter shape. The comparison applies equivalent ASCII `instr()` predicates in SQLite and verifies exact ordered result IDs before timing.

A preliminary local 9-repeat run of the equivalent harness produced these p50 observations (milliseconds):

| Case | Python post-filter | SQLite predicates |
|---|---:|---:|
| Common | 23.303 | 56.915 |
| Medium | 8.761 | 4.059 |
| Rare | 9.890 | 3.063 |

These are one local synthetic run, not stable benchmark claims. The common case favors the streaming Python path because it reaches 50 matches quickly; the medium/rare cases favor SQLite-side filtering in this harness. The comparison does not establish a production optimization: SQLite still has to evaluate predicates across candidate rows, and the SQL-side ordering/materialization cost changes the trade-off.

## Findings and next experiment

- Search cost depends strongly on match density and where matching rows occur in recency order, not only on total chunk count.
- Moving substring checks into SQL is not uniformly faster. A blanket rewrite would risk regressing common-query early-exit behavior.
- The more promising next experiment is an indexed candidate source (for example, FTS5) with exact post-filter verification and stable ordering. It must preserve all-term/same-chunk semantics, Unicode casefold behavior, workspace isolation, authorship visibility, and deterministic result order.
- Before any production change, evaluate representative Ukrainian and multilingual queries, ACL-heavy workspaces, cold/warm disk-backed databases, result parity, query plans, and p50/p95 latency across query-frequency distributions.

## Limits

Synthetic ASCII fixture only. SQLite `instr()` is not Unicode casefold-equivalent. The probe does not call `DocumentStore.search()`, use production schema/indexes, model workspace authorship predicates, or exercise disk-backed SQLite, concurrent writers, FTS5, real user queries, or API latency. No production defect, capacity limit, or SLO conclusion is claimed. No runtime, API, schema, tests, dependencies, or CI workflows changed.
