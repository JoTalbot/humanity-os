# Documents authorship-filter selectivity probe

## Research question

Does a covering index on the synthetic `resource_authorship` registry improve the
authorship `EXISTS` check used by workspace-bounded Documents pagination, and
does the result vary with the proportion of personal-private records?

The probe compares the existing registry primary-key shape
`(resource_type, resource_id)` with an additional covering candidate:
`(resource_type, resource_id, workspace_id, visibility, actor_kind, actor_id)`.
Both variants preserve the same workspace predicate, private-author visibility
rule, row-value cursor, ordering, and page limit.

## Reproduction

```bash
python benchmarks/probe_authorship_filter_selectivity.py --rows 100000 --private-every 5 --repeats 15
```

Run separate invocations with `--private-every 0`, `2`, `5`, and `11`
to vary private-row density. The fixture is deterministic and uses an in-memory
SQLite database. The output includes p50/p95 wall time and
`EXPLAIN QUERY PLAN` details. The probe checks ordered-ID parity internally.

## What this can establish

- Whether SQLite selects the candidate index in this synthetic query shape.
- Whether the candidate changes observed in-memory query latency under the
  chosen fixture and private-row distribution.
- Whether both index variants preserve the same visible page.

## What this cannot establish

- Production latency, throughput, RSS, disk footprint, write amplification,
  concurrent-reader behavior, WAL contention, or capacity.
- That a wider index should be added to the production schema.
- That the fixture's private-row distribution represents real workspaces.
- That an observed timing difference is stable across SQLite versions,
  filesystem/cache states, hardware, or realistic document payloads.

The candidate adds index maintenance and storage cost to every authorship write.
A production adoption decision requires representative database copies,
write-heavy measurements, multiple SQLite versions, and migration/rollback
analysis. The benchmark does not alter production schema or runtime code.

## Validation status

The probe and focused tests are committed as research artifacts. Repository
pytest/Ruff and the checked-in benchmark have not been run in this connector
session. Exact-head GitHub Actions evidence is required before treating the
prototype as validated. This is not a production optimization recommendation.
