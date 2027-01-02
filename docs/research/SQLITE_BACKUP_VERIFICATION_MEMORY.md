# SQLite backup verification memory envelope

## Question

Does `KnowledgeStore.verify_backup()` retain memory proportional to the total serialized
payload size while validating a backup, and is cursor-at-a-time iteration a plausible
lower-memory alternative?

## Source observation

Inspected `src/humanity_os/store.py` on `main` commit
`39e058b2c48d7efdcbaa90fce21a535f634e0f1c`.

`verify_backup()` runs `fetchall()` for `knowledge` and each optional payload table:
`knowledge_conflicts`, `decisions`, `knowledge_revisions`, `evidence_assessments`,
`claims`, `claim_relations`, `reasoning_runs`, and `claim_assessments`. All result lists
remain referenced until the connection block exits. Only afterward does the function
iterate the lists and call each Pydantic model's `model_validate_json()`.

The ownership pattern therefore retains all raw SQLite rows simultaneously, in addition
to the SQLite page cache and subsequent validation allocations. This is a source-level
memory-scaling concern, not evidence of an observed production outage.

## Synthetic probe

Run on Linux with Python 3.13.5 and SQLite 3.46.1:

```sh
python benchmarks/probe_backup_verification_memory.py
```

The stdlib-only probe creates nine payload tables matching the table families above.
It starts a fresh subprocess for each mode and size, records the process high-water RSS
before and after validation, and checks that both modes validate the same row count.

| Approximate serialized payload | Rows | Current `fetchall()` shape: peak RSS delta | Cursor-at-a-time shape: peak RSS delta |
|---:|---:|---:|---:|
| 12 MiB | 3,087 | 14.8 MiB | 0 MiB |
| 48 MiB | 12,348 | 61.2 MiB | 0 MiB |
| 96 MiB | 24,696 | 122.7 MiB | 0 MiB |

The observed fetchall deltas are approximately linear with payload size in this synthetic
grid. The streaming mode stayed below the subprocess's previously observed high-water
mark, so `0 MiB` means no measurable *incremental high-water RSS* in this run, not zero
memory consumption.

## Interpretation

- The current source shape can materialize every serialized payload row at once before
  validation begins. For larger backups, this adds a second in-memory representation of
  the payloads and can amplify peak memory beyond the database file size.
- Iterating one table cursor and validating each row before advancing avoids retaining
  the complete set of Python row tuples/strings. The probe shows the expected direction
  under controlled synthetic payloads.
- This does not establish the exact peak RSS of `KnowledgeStore.verify_backup()`.
  Pydantic model allocations, real payload-size distributions, SQLite cache behavior,
  `PRAGMA integrity_check`, Python allocator behavior, and platform-specific RSS units
  were not represented equivalently.
- The probe does not measure encrypted backup verification, full restore, concurrent
  access, disk I/O, throughput, or end-to-end application memory.

## Recommendation and acceptance gates

Treat cursor-at-a-time validation as a low-risk candidate for a separate implementation
change, not as an automatic production patch. Before adoption:

1. Preserve the existing table-optional behavior for older backups.
2. Preserve the exact model validation performed for every row and the returned
   knowledge-record count.
3. Ensure malformed payloads still fail closed with the same useful exception boundary.
4. Add tests proving later-table corruption is detected after earlier rows have streamed,
   without changing or partially restoring any active database.
5. Measure real owner-approved backup fixtures in fresh subprocesses, including
   representative small and large payload distributions.
6. Compare peak RSS and elapsed time against the current implementation using the
   repository's declared dependencies and exact-head CI.

No production code, schema, API, authentication, authorization, tests, dependencies,
workflows, or restore behavior was changed for this research.
