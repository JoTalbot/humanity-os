# SQLite document pagination index: write and storage cost

**Status:** research-only. This note complements
[DOCUMENT_PAGINATION_INDEX_SHAPES.md](DOCUMENT_PAGINATION_INDEX_SHAPES.md).
It does not recommend a production migration.

## Question

The pagination experiment found that
`(workspace_id, created_at DESC, id DESC)` can expose a useful cursor range
and avoid a temporary sort. That read-side result is incomplete without the
cost of maintaining and storing the wider index. This probe compares:

1. no secondary document index (control);
2. `documents(workspace_id)`;
3. `documents(workspace_id, created_at DESC, id DESC)`.

The fixture includes the principal document columns and variable-length
content, ten workspaces, deterministic IDs/timestamps, and a fixed insertion
order. Each variant is built in a fresh in-memory SQLite database. Timing
covers `executemany` plus commit with the index already present.

## Reproduction

```bash
python benchmarks/probe_document_index_write_cost.py
python benchmarks/probe_document_index_write_cost.py --rows 500000 --repetitions 9
```

The report includes SQLite version, p50/p95 insert samples, database page
footprint, and per-index bytes when SQLite's `dbstat` virtual table is
available. The control still includes the table primary-key index; it means
no additional workspace/pagination index.

## Isolated scratch observation

Python 3.13.5 / SQLite 3.46.1, 100,000 synthetic rows, five fresh in-memory
databases per variant, 4 KiB pages:

| Variant | Median insert + commit | DB footprint | Secondary index |
|---|---:|---:|---:|
| No secondary index | 180.26 ms | 72.72 MiB | n/a |
| Workspace-only | 240.22 ms | 74.83 MiB | 2.11 MiB |
| Workspace + created_at + id | 310.93 ms | 82.25 MiB | 9.54 MiB |

The composite-index variant took about 1.73x the control's insert time and
stored about 4.5x the workspace-only index bytes in this fixture. The database
footprint increased by about 7.42 MiB versus workspace-only. These are
single-machine in-memory observations; small timing differences are noisy and
must not be treated as a production write-latency estimate.

## Interpretation and limits

- This measures index maintenance during a single bulk insert transaction,
  not individual request latency, WAL growth, fsync, concurrent writers,
  checkpoint behavior, migration lock duration, or steady-state mixed reads
  and writes.
- The synthetic text widths, workspace distribution, row order, SQLite build,
  cache behavior, and filesystem differ from real installations.
- `dbstat` index bytes describe this fixture's B-tree pages, not a guaranteed
  on-disk delta after VACUUM or a live database migration.
- The control retains the primary-key index. The benchmark does not include
  document_chunks, document_sources, resource_authorship, or their indexes.
- The read-side pagination result from the companion experiment and this
  write/storage result must be evaluated together. A production decision also
  needs representative database sizes, realistic insert/update/delete mixes,
  WAL and checkpoint measurements, migration duration/locking, rollback, and
  exact query-result parity on every supported SQLite version.
- Never weaken workspace or authorship predicates to improve index use.

## Current engineering conclusion

The composite index is a plausible read-path optimization, but its wider
B-tree has measurable write and storage costs in the synthetic fixture.
No production index, schema, query, migration, or runtime change is proposed.
Keep the existing implementation as the correctness reference until a
representative mixed-workload experiment justifies the trade-off.
