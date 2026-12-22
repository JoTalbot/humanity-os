# Claim cycle index: retained WAL footprint probe

## Question

The contention harness in PR #1120 reports the main database file after writer
connections close. That number does not describe the live DB + WAL footprint
while a keeper connection remains open. This probe compares the baseline
schema with the proposed covering cycle-check index while retaining the WAL
sidecar until it can be measured before checkpoint.

## Method

The standard-library-only script creates a fresh file-backed SQLite database
for every case, enables WAL mode and `synchronous=NORMAL`, and sets
`wal_autocheckpoint=0` on the keeper and writer connections. A keeper
connection remains open while independent writer connections run the same
recursive `depends_on` reachability query inside `BEGIN IMMEDIATE`, reject
cycle-producing edges, and commit accepted edges.

After all writers close, the script records the main DB and `-wal` sidecar
sizes before checkpoint. It then records the result of `wal_checkpoint(FULL)`,
runs `wal_checkpoint(TRUNCATE)`, and records the post-truncate file sizes.
The FULL tuple is SQLite's (busy, log frames, checkpointed frames) result.
The TRUNCATE tuple is recorded separately. Each arm starts from a fresh
fixture; setup WAL is truncated before timed writers begin.

## Smoke execution

Python 3.13.5 / SQLite 3.46.1, one repeat, 40 attempts per worker, 1 and 2
writers (four cases total):

| Writers | Index | Attempts | Accepted / rejected | WAL before checkpoint | Main DB before checkpoint | Combined |
|---:|:---:|---:|---:|---:|---:|---:|
| 1 | no | 40 | 20 / 20 | 473,832 B | 638,976 B | 1,112,808 B |
| 1 | yes | 40 | 20 / 20 | 580,952 B | 774,144 B | 1,355,096 B |
| 2 | no | 80 | 43 / 37 | 984,712 B | 638,976 B | 1,623,688 B |
| 2 | yes | 80 | 43 / 37 | 1,236,032 B | 774,144 B | 2,010,176 B |

All four cases had zero SQLite errors. FULL checkpoint results were
`(0, 115, 115)`, `(0, 141, 141)`, `(0, 239, 239)`, and `(0, 300, 300)`
for baseline/1, candidate/1, baseline/2, and candidate/2 respectively. Each
TRUNCATE returned `(0, 0, 0)`; post-truncate WAL size was 0 bytes.

These are smoke-sized synthetic observations, not stable comparative
estimates. They demonstrate that retained WAL bytes are measurable separately
from the main DB file, and that the candidate arm produced larger main-file
and combined pre-checkpoint footprints in this tiny fixture. Do not infer
production WAL growth, checkpoint pressure, throughput benefit, or an adoption
decision from four short cases.

## Reproduction

```sh
python benchmarks/benchmark_claim_cycle_index_wal_footprint.py
python benchmarks/benchmark_claim_cycle_index_wal_footprint.py --transactions 1000 --repeats 5
```

The script defaults to 1/4/8 writers, 240 attempts per worker, and three
randomized repeats. It uses only temporary databases and does not open the
application store.

## Evidence boundary and decision

- The script was executed locally with a reduced smoke configuration; the
  committed CLI has not yet been executed from a repository checkout.
- No repository pytest/Ruff or exact-head GitHub Actions SUCCESS is claimed.
- No pinned-reader checkpoint blockage is modeled; that mechanism is covered
  separately by the WAL snapshot/checkpoint research in PR #991.
- No production DB, sustained WAL pressure, representative graph topology,
  filesystem durability, or application/SLO validation is claimed.
- Preserve the existing decision: do not adopt the candidate index in
  production on current synthetic evidence. Keep schema/runtime/WAL defaults
  unchanged pending longer representative and application-level validation.


## Controlled repeat: retained WAL under writer contention (2026-12-22)

A three-repeat follow-up was run against the fetched benchmark logic in an isolated Python runtime. This is a **source-equivalent reproduction**, not a direct invocation of the committed CLI from a repository checkout. Environment: Python 3.13.5, SQLite 3.46.1, Linux x86_64. Each case used a fresh file-backed fixture, 120 attempts per writer, randomized baseline/candidate order, WAL mode, `synchronous=NORMAL`, and `wal_autocheckpoint=0`. The fixture includes the production-shaped claim tables, source/target indexes, recursive `depends_on` CTE, and `BEGIN IMMEDIATE` insert path.

Medians across three fresh runs per cell (baseline → candidate):

| Writers | Throughput attempts/s | p99 latency ms | WAL bytes before checkpoint | Combined DB+WAL bytes before checkpoint |
|---:|---:|---:|---:|---:|
| 1 | 1,241.2 → 1,453.2 (+17.1%) | 2.635 → 2.028 (-23.0%) | 1,409,072 → 1,722,192 (+22.2%) | 2,048,048 → 2,496,336 (+21.9%) |
| 4 | 877.7 → 1,133.3 (+29.1%) | 2.881 → 5.612 (+94.8%) | 5,627,952 → 7,111,152 (+26.4%) | 6,266,928 → 7,885,296 (+25.8%) |
| 8 | 643.7 → 676.2 (+5.0%) | 4.552 → 3.991 (-12.3%) | 11,770,872 → 14,593,072 (+24.0%) | 12,671,992 → 15,690,800 (+23.8%) |

All 18 cases reported zero SQLite errors. For each writer count, accepted/rejected outcomes matched between paired baseline/candidate runs in every repeat. Every FULL checkpoint returned `busy=0` with `log_frames == checkpointed_frames`; every subsequent TRUNCATE returned `(0, 0, 0)` and left a zero-byte WAL sidecar. The candidate's pre-checkpoint WAL and combined DB+WAL footprints were consistently larger. The four-writer candidate p99 was materially worse despite higher median throughput; this is a tail-latency warning, not evidence of a universal throughput improvement.

### Interpretation

This longer synthetic series strengthens the direction of the storage result: the candidate index increased retained pre-checkpoint WAL by about 22–26% and combined live DB+WAL footprint by about 22–26% in these fixtures. Throughput improved in the three sampled cells, but p99 moved in different directions and regressed sharply at four writers. These medians are not stable estimates for HUMANITY OS production: the graph is a simple chain, there are only three short repeats, and the run is source-equivalent rather than committed-CLI/application execution. A zero FULL-checkpoint busy flag plus equal frame counts describes this fixture's checkpoint completion; it does not model pinned-reader blockage (see PR #991).

**Decision unchanged:** do not adopt the candidate index in production. Keep runtime/schema/WAL defaults unchanged until committed CLI execution, representative graph/workspace distributions, sustained workload and pinned-reader checkpoint tests, application-level measurements, and exact-head validation are available.

### Validation boundary

- 18 source-equivalent benchmark cases; 3 fresh runs per baseline/candidate × 1/4/8 writer cell; 120 attempts per writer.
- No repository pytest/Ruff, direct committed-CLI checkout run, exact-head GitHub Actions SUCCESS, production DB, application SLO, or durability claim is made.
- Raw per-case observations and the aggregation are retained in the conversation's research execution; table values above are medians across the three samples.
