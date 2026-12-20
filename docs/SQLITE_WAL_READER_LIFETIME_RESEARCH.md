# SQLite WAL reader lifetime: checkpoint-retention research

**Status:** executable semantics prototypes; no production code changed.  
**Owner:** Agent 5.  
**Branch:** `agent-5/research-wal-reader-checkpoint`.

## Question

The Reasoning Engine read-session proposal keeps one SQLite read transaction open across graph, knowledge, evidence, and lineage reads. Does a long-lived reader have an operational cost even when it is read-only and correctly pins a consistent snapshot?

## Finding

Yes. In WAL mode, a reader that has established an old snapshot can prevent a checkpoint from advancing past frames still needed by that reader. Writers can continue committing, but the WAL can retain frames until the reader ends. A shared snapshot is therefore a correctness boundary with a lifecycle/retention cost; it must not be treated as an unbounded request-scoped resource.

The executable fixture holds a read transaction after its first SELECT, commits 32 writes from a second connection, then runs a passive checkpoint. In the observed run:

- the reader continued to see 0 rows while 32 rows were committed;
- `PRAGMA wal_checkpoint(PASSIVE)` returned `(busy=0, log=32, checkpointed=0)`;
- the WAL file was 131,872 bytes while the reader pinned the snapshot;
- after ending the reader transaction, `wal_checkpoint(TRUNCATE)` returned `(0, 0, 0)`;
- a fresh connection observed all 32 committed rows.

Run:

```bash
python benchmarks/prototype_sqlite_wal_reader_checkpoint.py
```

Expected first line:

```
PASS: long-lived reader pins WAL checkpoint progress; closing it permits truncation
```

Exact frame counts and byte sizes are environment-dependent. This is a deterministic SQLite semantics demonstration on a temporary one-table database, not a throughput, storage-growth, or production workload benchmark.

## Overlapping-reader experiment

A second executable fixture models two staggered snapshots and three writer batches (16 commits each):

```bash
python benchmarks/prototype_sqlite_wal_overlapping_readers.py
```

Observed local run:

- reader A started at 0 rows; after 16 commits reader B started and saw 16 rows;
- after the next 16 commits, both readers were active and PASSIVE checkpoint returned `(0, 32, 0)`;
- after reader A (the oldest snapshot) exited, checkpoint advanced to `(0, 32, 16)` while reader B remained active;
- after 16 more commits, reader B still saw its original 16-row snapshot and checkpoint returned `(0, 48, 16)`;
- after reader B exited, TRUNCATE checkpoint returned `(0, 0, 0)`, and a fresh connection saw all 48 rows;
- the fixture reported a 197,792-byte WAL and writer commit median/max of 0.632/2.185 ms for 48 individual commits.

This supports a more precise operational conclusion: the oldest active snapshot sets the checkpoint floor; when it exits, checkpoint can advance to the next-oldest reader's boundary, but later writes can still remain uncheckpointed until that reader exits. The latency numbers are incidental single-run measurements without a no-reader control group and must not be interpreted as reader overhead, capacity, or production performance.

## Reader-count matrix

Added a controlled matrix for 0, 1, 2, 4, and 8 simultaneous readers:

```bash
python benchmarks/prototype_sqlite_wal_reader_count_matrix.py
```

Method:

- five independent trials per reader count, each on a fresh temporary WAL database;
- 128 individual writer transactions/commits per trial;
- auto-checkpoint disabled to isolate explicit checkpoint behavior;
- all readers establish their snapshot before the writer workload starts;
- sample PASSIVE checkpoint tuple and WAL file size before readers close;
- close readers, run TRUNCATE, and verify a fresh read sees all 128 committed rows.

One local run produced these medians across five trials:

| Readers | Writer commit median (ms; median of trial medians) | Writer commit p95 (ms; median across trials) | WAL bytes before reader close | PASSIVE checkpoint median `(busy, log, checkpointed)` |
|---:|---:|---:|---:|---:|
| 0 | 0.6129 | 1.2457 | 527,392 | (0, 128, 128) |
| 1 | 0.6598 | 1.0628 | 527,392 | (0, 128, 0) |
| 2 | 0.5502 | 1.0138 | 527,392 | (0, 128, 0) |
| 4 | 0.5140 | 0.8028 | 527,392 | (0, 128, 0) |
| 8 | 0.5002 | 0.8057 | 527,392 | (0, 128, 0) |

All 25 trials passed snapshot visibility, final row-count, and post-reader TRUNCATE assertions. With no reader, PASSIVE checkpoint copied all 128 frames. With one or more readers, it copied zero frames while preserving the established old snapshot; after reader close, TRUNCATE completed.

Interpretation is deliberately narrow:

- **Reader presence, not reader count, dominated this fixture's checkpoint result.** Every reader shared the same pre-write snapshot, so adding more readers did not increase WAL bytes beyond the fixed writer workload.
- **No writer-latency penalty is established.** The measured latency distributions overlap and do not increase monotonically with reader count. This serial, single-process microbenchmark has no production contention and is too small to support capacity or throughput claims.
- **WAL byte size is workload-determined here.** It was the same across all groups because each trial generated the same 128 writes; the important difference is how many frames could be checkpointed before readers closed.
- A production-like test still needs staggered reader start/end times, real schema/query mix, sustained writers, process-level concurrency, longer duration, and an explicit no-reader control.

## Implications for the Reasoning Engine read-session design

1. **Bound the session lifetime.** Start the read transaction immediately before the first required read and end it immediately after the immutable result/provenance payload is assembled. Do not include model/provider latency, user interaction, network calls, or result persistence inside the transaction.
2. **Close on every exit path.** Success, cancellation, timeout, and exceptions must rollback/close the reader. A leaked connection can pin an old WAL snapshot after the request has logically ended.
3. **Keep writes separate.** Persist the completed reasoning run only after the read session closes, using the existing write path.
4. **Measure retention, not just query latency.** In real-schema concurrency tests, record session duration, WAL file bytes, checkpoint log/checkpointed frame counts, writer commit latency, and time to checkpoint completion after readers close.
5. **Exercise overlapping readers.** Test multiple simultaneous reasoning sessions with staggered start/end times and sustained writers. The oldest active snapshot may constrain checkpoint progress even if newer readers finish.
6. **Do not tune global WAL settings from these fixtures.** Checkpoint policy, busy timeout, synchronous mode, and auto-checkpoint thresholds require production-like measurements and must not be changed as a side effect of this research.

## Production acceptance gates

Before shipping a shared read-session implementation, add tests against the actual application database/schema that:

- prove the session is closed after normal completion, exceptions, cancellation, and persistence failure;
- prove a writer can commit while a reader retains its snapshot;
- observe checkpoint progress while one and multiple readers remain active;
- verify checkpoint completion after the oldest reader exits;
- bound the read-phase duration independently of slow model/provider work;
- assert no read transaction remains open when writes to reasoning-run/audit tables begin;
- preserve workspace/principal visibility and all existing traversal/evidence semantics.

Do not weaken authorization, raise request/graph limits, or claim production snapshot consistency based on these experiments. The prototypes complement the cross-store snapshot work in PR #651 and the independent transition experiment in PR #658; they do not modify either branch.

## Oldest-snapshot age under short-reader churn

Added a third lifecycle dimension: how long the oldest active snapshot remains open while newer, short-lived readers repeatedly come and go.

Run:

```bash
python benchmarks/prototype_sqlite_wal_snapshot_age.py
```

Method:

- three fresh WAL databases with the oldest reader held for 8, 32, or 96 writer commits;
- while it remains open, short read-only transactions are opened every eight commits, verify their own stable snapshot across a concurrent writer commit, then close;
- sample PASSIVE checkpoint tuple and WAL bytes while the oldest reader is still active;
- close the oldest reader, sample PASSIVE checkpoint again, then perform 32 further writes with periodic checkpoints and a final TRUNCATE;
- assert the oldest reader continues to see its initial empty snapshot, no frames are checkpointed while it pins that snapshot, the checkpoint catches up after release, and all final rows remain visible.

The experiment distinguishes **reader count from oldest-snapshot age**: transient newer readers do not release the checkpoint floor imposed by the original reader. The expected checkpointed-frame count remains zero while that oldest snapshot is active, then catches up to the accumulated write frames after it closes. Exact WAL byte sizes and frame tuples are runtime-dependent; the fixture measures age in writer commits, not wall-clock time or production storage growth.

This remains a semantics/lifecycle experiment. It does not establish a safe maximum read-session duration. Production acceptance still requires real-schema concurrency tests with wall-clock session-age histograms, sustained writes, process-level contention, WAL bytes, checkpoint lag, and time-to-recovery after the oldest reader exits.

## Wall-clock oldest-reader age with no-reader controls

Added a fourth fixture:

```bash
python benchmarks/prototype_sqlite_wal_wall_clock_age.py
```

For each requested hold interval (0.10, 0.30, and 0.75 seconds), the script creates separate fresh WAL databases for a no-reader control and a pinned-reader case. The writer commits continuously during the measured interval with auto-checkpoint disabled. It records elapsed interval, commit count, PASSIVE checkpoint tuple, WAL bytes, and elapsed time for the final TRUNCATE after releasing the reader.

One local run:

| Requested interval | Case | Commits | PASSIVE `(busy, log, checkpointed)` | WAL bytes before release | TRUNCATE seconds |
|---:|---|---:|---:|---:|---:|
| 0.10 s | control | 164 | (0, 164, 164) | 675,712 | 0.000117 |
| 0.10 s | pinned | 191 | (0, 191, 0) | 786,952 | 0.001592 |
| 0.30 s | control | 411 | (0, 414, 414) | 1,705,712 | 0.000183 |
| 0.30 s | pinned | 439 | (0, 442, 0) | 1,821,072 | 0.004751 |
| 0.75 s | control | 976 | (0, 983, 983) | 4,049,992 | 0.000345 |
| 0.75 s | pinned | 1,069 | (0, 1,076, 0) | 4,433,152 | 0.002031 |

All six cases passed row-count validation and final TRUNCATE. The pinned reader retained its snapshot and PASSIVE checkpoint copied zero frames; controls without a reader checkpointed all reported frames. The run demonstrates the expected retention mechanism across wall-clock intervals, but the commit counts, WAL bytes, and sub-millisecond recovery timings are environment-sensitive. The pinned/control commit-count difference is not evidence of a performance benefit or penalty: these are sequential single-process runs without randomized ordering or repeated statistical trials. The reported TRUNCATE duration is a local call measurement, not a production recovery SLO.

For production-relevant conclusions, repeat with randomized paired order, many trials, real schema/query mix, process-level writer contention, and sustained workloads. Record distributions (not one-run medians) for oldest-reader age, WAL bytes, checkpoint lag, writer latency, and checkpoint completion after release.



## Randomized paired multi-process writer experiment

Added an executable fixture:

```bash
python benchmarks/prototype_sqlite_wal_multiprocess_pairs.py
```

Method:
- five paired trials, each comparing a no-reader control with a pinned-old-snapshot case;
- control/pinned execution order is shuffled within each pair using a fixed seed (20261220);
- two independent writer processes each perform 64 individual commits against the same fresh WAL database;
- writer connections remain open until checkpoint and WAL observations are captured, preventing connection teardown from obscuring the pre-release WAL state;
- record aggregate writer wall time, per-commit median/p95/max, PASSIVE checkpoint tuple, WAL bytes, and TRUNCATE duration after releasing the reader;
- assert stable empty snapshot while pinned, all 128 committed rows after release, expected checkpoint progress, and successful final TRUNCATE.

One local run (five pairs):
| Case | Median commit latency | Median p95 commit latency | Median writer wall time | Median WAL bytes | PASSIVE checkpoint |
|---|---:|---:|---:|---:|---|
| No-reader control | 0.6089 ms | 1.2815 ms | 1.232766 s | 527,392 | (0, 128, 128) in all trials |
| Pinned reader | 0.6037 ms | 1.0840 ms | 1.002881 s | 527,392 | (0, 128, 0) in all trials |

All ten cases passed the row-count and final TRUNCATE assertions. The pinned snapshot prevented PASSIVE checkpoint progress in every trial; the no-reader controls checkpointed all 128 frames. WAL size was identical because each case generated the same fixed write workload. The overlapping latency/wall-time results do not establish that readers improve or do not affect writer performance: five pairs, two local processes, host scheduling, and a tiny synthetic table are insufficient for causal or capacity claims. The benchmark is a reproducible next step beyond the serial fixtures, not a production workload model. Next acceptance step: increase repetitions and process count, randomize more broadly, use representative schema/query mix, and publish paired per-trial distributions/confidence intervals.


### CI lint follow-up

Exact-head CI run #3235 failed at Ruff BLE001 because the multi-process prototype caught broad `Exception` in its writer worker. Narrowed the handler to `sqlite3.Error`, which matches the database operations handled by that worker; no benchmark scenario or measurement semantics changed. A new exact-head CI run is required to validate the correction.


### Multi-process harness failure handling

The randomized paired prototype now collects worker results with a monotonic deadline and short polling intervals. It detects workers that exit before publishing, rejects duplicate worker results, and reports partial-result counts. Cleanup releases workers, waits for a bounded grace period, then terminates/kills stragglers; queue feeder threads are closed on handled collection failures and normal completion. This is harness reliability work only; workload, commit count, checkpoint sampling, and reported measurements are unchanged. The next exact-head CI run validates lint and repository tests; the prototype itself remains a manually executable benchmark rather than part of pytest.


## Default auto-checkpoint threshold experiment

Added `benchmarks/prototype_sqlite_wal_autocheckpoint.py` to test the lifecycle result under SQLite's default `wal_autocheckpoint=1000` page threshold rather than disabling auto-checkpointing.

Method:
- three randomized paired trials, control/pinned order shuffled with fixed seed `20261220`;
- 1,200 single-row commits per case, fresh temporary WAL database each time;
- a read-only transaction establishes an empty snapshot before writes in the pinned case;
- writer connection remains open while recording WAL bytes and `PRAGMA wal_checkpoint(PASSIVE)`;
- release the reader, require `TRUNCATE` to return `(0, 0, 0)`, and verify all 1,200 rows.

Executed locally with Python sqlite3; all six cases passed. In every control, PASSIVE checkpoint completed all reported frames: `(0, 217, 217)`. In every pinned case, the reader retained its zero-row snapshot and PASSIVE checkpoint left most frames outstanding: `(0, 1217, 2)`. WAL size before explicit PASSIVE was 4,120,032 bytes in controls and 5,014,072 bytes in pinned cases in this run. Every post-release TRUNCATE succeeded and all final row counts were 1,200.

Interpretation: the retention effect persists with SQLite's default auto-checkpoint threshold; automatic checkpoint attempts do not make a pinned old snapshot disappear. The exact frame counts/WAL bytes depend on page layout and runtime. Three local pairs are a small semantics/lifecycle check, not production storage-growth, writer-latency, or capacity evidence. Commit medians/p95 overlap and are not used to claim a performance effect. This fixture does not recommend changing the application's WAL settings.


## Checkpoint-mode behavior while a reader pins an old snapshot

Added `benchmarks/prototype_sqlite_wal_checkpoint_modes.py` to compare all four SQLite checkpoint modes while a read-only transaction retains a pre-write snapshot.

Run:

```bash
python benchmarks/prototype_sqlite_wal_checkpoint_modes.py
```

Method:
- five randomized trials per mode, each on a fresh temporary WAL database;
- one reader establishes a snapshot before the writer performs 64 individual commits;
- auto-checkpoint is disabled to isolate the explicit checkpoint call;
- `busy_timeout` is 25 ms; record the checkpoint status tuple and elapsed time;
- verify that the pinned reader still sees zero rows, a fresh reader sees all 64 commits, and TRUNCATE succeeds after the reader closes.

Local execution with Python sqlite3 passed all 20 cases. Median observations:

| Mode | busy values | Median elapsed | Median log frames | Median checkpointed frames |
|---|---:|---:|---:|---:|
| PASSIVE | 0 | 0.090 ms | 66 | 2 |
| FULL | 1 | 25.761 ms | 66 | 2 |
| RESTART | 1 | 25.694 ms | 66 | 2 |
| TRUNCATE | 1 | 25.778 ms | 66 | 2 |

All four modes preserved the old reader snapshot; fresh readers saw all 64 committed rows. After releasing the reader, every final TRUNCATE returned `(0, 0, 0)`.

The narrow operational observation is that PASSIVE returned promptly with partial checkpoint progress, while FULL/RESTART/TRUNCATE reached the configured busy timeout and reported `busy=1` in this fixture. These elapsed times are local call durations, not production latency estimates. Exact status tuples and timings depend on SQLite version, page layout, filesystem, and scheduling. The test does not establish a safe production checkpoint policy or recommend changing global settings. A production read-session design should not invoke a potentially waiting checkpoint synchronously inside a request's critical read phase; checkpoint ownership and policy remain an operational decision requiring representative workload evidence.
