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
