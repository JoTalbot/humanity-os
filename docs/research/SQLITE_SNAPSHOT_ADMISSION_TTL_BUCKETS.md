# TTL-bucketed SQLite snapshot admission: bounded aggregation prototype

## Research question

R436 replaced SQL `SUM()` with an exact Python integer scan while holding `BEGIN IMMEDIATE`. This avoids SQLite-version-dependent aggregate overflow/rounding, but the accounting cost is O(A) in active reservations for every admission, where A is the number of live snapshots. Under contention, that scan extends the serialized write-transaction critical section.

Can the aggregate be made exact while bounding the accounting scan independently of active reservation cardinality?

## Proposed invariant

The prototype stores global and per-principal counters grouped by the reservation's integer-second `expires_at`. The maximum TTL is 900 seconds. All operations that admit or report usage advance one database-wide logical clock in a `BEGIN IMMEDIATE` transaction; clock regression is rejected.

At a successful operation with logical time t, every unexpired reservation must have an expiry in:

`{t + 1, t + 2, ..., t + 900}`

There are at most 900 distinct integer expiry values.

The hot-path reader validates this domain before aggregation: it rejects any
bucket at or behind the current logical time or beyond the next 900 seconds,
then reads only the indexed expiry range. This prevents a structurally
well-formed but impossible future bucket from invalidating the bounded-scan
assumption unnoticed. The check is fail-closed; it does not repair the ledger. Since the logical clock is monotonically non-decreasing, a later operation cannot make an already-expired bucket live again. Therefore global and per-principal totals can be accumulated from at most 900 bucket rows per scope, regardless of whether there are 900 or 9 million active reservations.

This is a cardinality bound on the bucket scan, not a latency or throughput claim.

## Prototype

`benchmarks/prototype_sqlite_expiry_bucket_admission.py` implements:
- Global and per-principal counters for snapshots, rows, and UTF-8 identifier bytes, keyed by `(scope, expires_at)`.
- Reservation rows retained for idempotent release and exact bucket decrements.
- Atomic reservation, bucket update, expiry purge, and quota check under `BEGIN IMMEDIATE`.
- Exact Python-integer accumulation over the bounded bucket set; no SQL `SUM()`.
- A persistent database-wide monotonic logical clock and rejection of time regression.
- A quota-policy fingerprint to prevent multiple processes from applying different limits to one ledger.

`tests/test_sqlite_expiry_bucket_admission_probe.py` covers the 900-bucket upper bound, exact expiry reclamation, clock regression, release idempotence, global/principal quota enforcement, policy mismatch, and concurrent connections attempting to overbook.

## Critical assumptions and risks

1. **One trusted logical clock.** All writers and readers must use the same database clock contract. Callers must not supply arbitrary wall clocks. A process with a faster clock can advance the watermark and cause slower callers to be rejected; clock regression is intentionally fail-closed. A production API should obtain time inside the storage layer from one injected clock source, not accept a caller-provided timestamp.
2. **Integer-second TTL.** The 900-bucket proof depends on integer-second expiry and a hard 900-second TTL. Millisecond expiry or longer TTL changes the bound.
3. **Reservation lifecycle atomicity.** Reservation insertion and both counter increments commit together. Release removes the reservation and decrements both scopes in the same transaction. Expiry cleanup removes reservation rows and buckets in the same transaction.
4. **Crash consistency.** SQLite transaction atomicity protects the row/counter update pair, but crash recovery, filesystem durability, backup/restore, and corruption handling still need dedicated tests.
5. **Scope cardinality.** Per-principal counters add at most one row per principal per expiry bucket. The global bound is 900; total bucket rows across all principals can still scale with active principals.
6. **Hot global row contention.** Every admission writes the global expiry bucket and takes `BEGIN IMMEDIATE`; this is still a single-writer design. The prototype reduces aggregation work, not SQLite's writer serialization.
7. **Migration and reconciliation.** A production rollout needs a versioned backfill from reservation rows, transactional dual-write or maintenance-window migration, and a reconciliation routine that detects counter drift. No migration is implemented here.
8. **No multi-host shared-storage claim.** SQLite WAL and locking assumptions remain local-host concerns; this does not make a shared network filesystem a safe distributed coordination layer.

## Comparison with R436

| Design | Admission accounting work | Exactness | Main cost |
|---|---:|---|---|
| SQL `SUM()` | O(A) in SQLite | Version-dependent overflow/rounding behavior | Aggregate implementation semantics |
| Python streaming scan | O(A) in Python | Exact arbitrary-precision integers | Long serialized transaction at high A |
| TTL expiry buckets | O(min(A, 900)) per scope | Exact if transactional counters remain consistent | Counter maintenance, global writer contention, migration/reconciliation |

The bucket design trades read/scan work for write amplification and stronger invariants. It is a candidate for measurement, not an automatic replacement.

## Benchmark plan (not yet executed)

Use the existing `benchmarks/benchmark_sqlite_snapshot_admission.py` as a contention baseline, then add a paired aggregation experiment:
- Active reservations: 1k, 10k, 100k, and 1M.
- Distinct expiry buckets: 1, 10, 100, and 900.
- Principals: 1, 100, and 10k, with skewed and uniform distributions.
- Journal modes: DELETE and WAL, same-host local filesystem.
- Measure reserve p50/p95/p99, transaction duration, rows visited, bucket rows visited, DB/WAL growth, and release/expiry cleanup cost.
- Include a skewed hot-principal case and concurrent reserve/release workloads.
- Assert exact equality between recomputed reservation totals and stored bucket totals after every workload.
- Run crash/reopen and deliberate counter-corruption experiments before any production decision.

No benchmark numbers or production capacity claims are made in this research batch.

## Status

Research-only prototype and focused regression tests added to the Agent 5 research branch. Exact-head CI and execution of the new tests/benchmarks are pending; no production source, schema, route, ACL, or runtime integration is included.


## Preliminary isolated measurement (exploratory, not a release gate)

A local Python/SQLite 3.13.5 / SQLite 3.46.1 experiment compared Python cursor
aggregation over reservation rows with aggregation over precomputed bucket rows.
It used synthetic reservations, 1/10/100/900 distinct expiry buckets, a warm-up,
and seven measured repetitions. All reservation and bucket totals matched
exactly. Representative medians:

| Reservations | Expiry buckets | Reservation scan | Bucket scan | Observed ratio |
|---:|---:|---:|---:|---:|
| 1,000 | 900 | 2.696 ms | 1.988 ms | 1.36x |
| 10,000 | 900 | 17.061 ms | 2.517 ms | 6.78x |
| 100,000 | 900 | 73.471 ms | 0.874 ms | 84.02x |
| 100,000 | 100 | 78.867 ms | 0.122 ms | 645.14x |

These are exploratory local measurements from an equivalent direct SQLite
microbenchmark, not results from the checked-in benchmark script and not
measurements of the full `reserve()` transaction. They show the expected
read-side scaling difference, but say nothing about the additional writes,
global writer lock, bucket maintenance, realistic storage latency, or tail
latency under contention. Do not use these ratios as a production sizing
estimate. The checked-in paired benchmark is the reproducible starting point
for subsequent same-host runs against the actual prototype implementations.


## Deterministic lifecycle conservation probe

Added `tests/test_sqlite_expiry_bucket_model_probe.py`, a seeded 600-operation
lifecycle test that interleaves reservations, releases, and logical-time
advances across multiple principals. After every operation it independently
recomputes expected reservation membership and global/per-principal
`(snapshots, rows, id_bytes)` totals from the reservation ledger, then
compares those values with the persisted bucket table. It also performs a
final expiry sweep and requires both ledgers to become empty.

This checks a stronger invariant than isolated reserve/release examples:
reservation rows and every corresponding aggregate bucket must remain in
exact conservation after arbitrary operation interleavings. The test is
deterministic and uses only the standard library plus the existing pytest
suite. It has been committed but not executed locally; exact-head CI is
required before treating it as validated.


## Fault-injection atomicity regressions

The focused probe now injects SQLite trigger failures after the reservation
ledger has begun changing: a bucket insert failure during `reserve()`, and a
bucket update failure during `release()`. Both operations must roll back the
entire transaction. The reserve case checks that neither reservation nor
global/principal bucket nor the logical-clock advance survives; the release
case checks that the reservation row and bucket totals remain unchanged.

These tests validate transaction rollback under deterministic SQL statement
failure. They do not simulate process termination, filesystem failure, power
loss, WAL recovery, or storage-device durability. Those remain separate
crash/reopen and deployment-environment experiments.

## Integer-storage overflow guard

SQLite arithmetic on integer-affinity columns can promote an overflowing
integer expression to REAL rather than raising an overflow error. A REAL
counter would invalidate the prototype's exact-integer accounting premise.
The prototype now constrains reservation, bucket, and logical-clock numeric
columns with typeof(value) = 'integer' checks. Its Python aggregation path
also rejects non-integer or negative bucket values instead of silently
coercing them.

The regression seeds a bucket at SQLite's maximum signed integer, attempts an
increment that SQLite would otherwise represent as REAL, and requires the
CHECK constraint to abort the statement while preserving the original integer
value. A subsequent admission must fail closed against the configured quota.
This is defensive storage-integrity coverage for the prototype; it is not a
migration strategy for an already-created database whose tables predate these
constraints, nor does it replace reconciliation of ledger drift.

## Malformed-bucket corruption guard

The aggregate reader now validates the bucket key as well as its counters:
expiry values must remain non-negative SQLite integers, and persisted bucket
rows must have a positive snapshot count. A malformed text expiry can evade
the numeric expiry purge under SQLite's storage-class comparison rules; a
zero-snapshot row is likewise impossible in a correctly maintained ledger.
Both are rejected as `corrupt_bucket_ledger` rather than included in quota
totals. Focused regressions inject each malformed row and require usage
accounting to fail closed. This detects these ledger shapes; it does not
repair them or establish general corruption recovery.

## Missing-bucket corruption guard

The release path now requires exactly one aggregate bucket row to be updated
for each scope. If an aggregate row is missing, release raises
`corrupt_bucket_ledger` and rolls back the reservation deletion and any
earlier scope update in the same transaction. This prevents a damaged
aggregate ledger from silently accepting a release that would increase drift.

A focused regression deletes the principal bucket before release, forcing the
global decrement to happen first and the principal update to miss. It then
checks that the exception restores the reservation and global bucket exactly.
This is a fail-closed response to a detected missing row; it does not provide
automatic repair or prove recovery from arbitrary database corruption.


## Explicit bucket-ledger reconciliation probe

The prototype exposes `audit_consistency()` as a read-only, full-ledger
integrity check. It derives expected global and per-principal expiry buckets
from reservation rows, validates persisted storage types and positive bucket
membership, then requires exact equality of every key and counter. It detects
missing/extra buckets and plausible positive under-count or over-count drift
that the bounded hot-path aggregate reader cannot distinguish from valid
state.

The audit deliberately does not repair counters. On mismatch it raises
`corrupt_bucket_ledger` and leaves the database unchanged. This defines the
research prototype's recovery boundary: admission and release remain
transactionally bounded operations, while drift detection is an explicit
maintenance/diagnostic scan over active reservation rows. A production design
must choose and validate an operational policy (for example, periodic
reconciliation plus fail-closed admission when the last successful audit is
too old); this prototype does not implement scheduling, freshness enforcement,
or automatic repair.

Focused regressions inject both understated and overstated but still-positive
row counters in global and principal buckets. They require detection and prove
that the audit does not silently mutate the ledger. A consistent multi-principal
case checks the audit summary. These tests have not been executed locally in
the connector-only environment; exact-head CI is still required.


## Paired full-reserve benchmark

Added `benchmarks/benchmark_sqlite_expiry_bucket_admission.py` to compare the
reservation-row scan and TTL-bucket prototypes through their actual
`reserve()` methods. Each case creates independent file-backed databases,
seeds equivalent active reservation ledgers, and times connection setup,
`BEGIN IMMEDIATE`, quota accounting, and reservation insertion. It reports
p50/p95 reserve latency, median ratio, and exact post-run usage totals.

The default matrix is 1k, 10k, and 100k active reservations with nine measured
reserve calls per design. The seed setup and database creation are excluded
from timed samples. A focused test checks exact accounting and rejects invalid
benchmark bounds.

This closes the gap between the earlier read-only aggregation microbenchmark
and the complete reserve transaction, but it remains single-process, one
principal, one expiry second, and no competing writers. It does not measure
lock contention, SQLITE_BUSY, WAL growth/checkpoint behavior, crash recovery,
or filesystem durability. No performance result or production capacity claim
is made until the checked-in benchmark is actually executed on the exact
validated branch head in a documented environment.

## Concurrent-writer benchmark

Added `benchmarks/benchmark_sqlite_expiry_bucket_contention.py` and its
focused test. The benchmark starts multiple worker threads together; each
worker has its own store instance, and each reserve operation opens its own
SQLite connection. Both accounting designs receive the same number of
attempts against independently created file-backed databases. It reports
successful reservations, `SQLITE_BUSY`/locked outcomes, unexpected errors,
and p50/p95/p99/max end-to-end reserve latency. The TTL-bucket case also runs
the read-only ledger consistency audit after the workload.

Run:

```sh
python benchmarks/benchmark_sqlite_expiry_bucket_contention.py
```

The default is four workers, 25 attempts per worker, and a 20 ms SQLite busy
timeout. Tune `--workers`, `--operations`, and `--timeout` to explore
contention/latency trade-offs. A busy outcome is reported separately rather
than treated as a successful admission. Exact post-run accounting is a hard
benchmark gate; unexpected errors or audit mismatches make the command fail. The JSON report separates `all_accounting_exact` from `benchmark_passed`: an exact ledger does not turn a run with unexpected worker errors into a passing benchmark.

This is a same-host thread-contention experiment, not a multi-host or
production workload. It measures concurrent reserve-only calls; it does not
yet cover release contention, long-held readers, WAL growth/checkpoint
progress, crash/reopen recovery, power loss, or filesystem durability. No
performance numbers are claimed because this connector-only batch did not
execute the benchmark or tests. The next decision gate remains repeated runs
on the exact validated commit, with both DELETE and WAL journal modes and a
separate held-reader/checkpoint experiment before any production adoption.



## Bounded release-token input

The release API now rejects tokens longer than 128 characters before opening a
SQLite connection. Generated reservation tokens are 32 URL-safe characters;
the larger fixed ceiling leaves room for future token formats while bounding
caller-controlled SQL bind input. The regression replaces the connection
factory with a fail-fast sentinel and proves oversized input is rejected
before database access. This is input-resource bounding only; it does not
change token entropy, authentication, or reservation ownership semantics.



## Negative-expiry corruption must survive the expiry sweep

The bucket expiry sweep now checks for negative integer expiry keys before
purging ordinary expired rows. A negative expiry can never be produced by the
reservation API; silently deleting it would erase evidence of ledger
corruption before the hot-path aggregate validator could reject it. Both
`usage()` and `reserve()` therefore fail closed and roll back their logical-clock
changes when such a row is present. This is a narrow corruption-detection
guard, not a general database repair or recovery mechanism.


## Preserve malformed reservation expiry evidence before purge

The expiry sweep now validates expiry-key storage in both the reservation
ledger and the aggregate bucket ledger before deleting expired rows. A
negative or non-integer expiry is impossible under the declared schema and
reservation API. Previously, the bucket path rejected negative integer keys,
but a malformed reservation-ledger expiry could be classified as expired and
deleted before the consistency audit observed it. The guard now fails closed
for either ledger and leaves the corrupt row intact; the surrounding
`BEGIN IMMEDIATE` transaction also rolls back the logical-clock advance.

Four focused fault-injection cases bypass SQLite CHECK constraints to seed
negative and text expiry values in each ledger. They require both `usage()`
and `reserve()` to reject the state, preserve the malformed row, and leave
the clock unchanged. This is structural corruption detection only: it does
not detect plausible positive counter drift on the hot path, which remains
the responsibility of the explicit full-ledger consistency audit.


## Release rejects malformed reservation payloads

The release path now validates the persisted reservation's principal identifier,
row count, identifier-byte count, and expiry key before deleting the reservation
or decrementing either aggregate bucket. This closes a separate lifecycle
boundary from expiry cleanup: a CHECK-bypassed negative or non-integer counter,
or an empty/oversized principal identifier, must not be consumed as a valid
release and thereby erase the malformed reservation evidence.

Five fault-injection regressions corrupt one reservation field at a time and
require release() to fail closed while preserving both the reservation row
and the global bucket counters. The validation remains intentionally narrow:
it rejects malformed reservation fields, while plausible positive counter
drift still requires the explicit full-ledger audit. No repository pytest or
Ruff result is claimed for this connector-only update.


## Release validates aggregate rows before decrement

A valid reservation is not sufficient evidence that its two aggregate rows are
safe to decrement. The release path now reads both the global and principal
bucket rows first and requires positive integer snapshot counts plus integer
row/identifier-byte totals at least as large as the reservation being released.
Missing rows, malformed SQLite storage classes, and under-sized counters fail
closed before the reservation or either bucket is changed. This prevents
CHECK-bypassed corruption and obvious aggregate underflow from being committed;
it does not replace the explicit full-ledger audit for plausible positive drift.

Twelve fault-injection regressions corrupt each counter family in each scope
(global and principal), including text storage classes and totals below the
reservation amount. They require the release to reject the state while
preserving the reservation and both aggregate rows. Repository pytest/Ruff and
CI have not been run for this update.


## Hot-path corruption-check complexity

The expiry sweep must preserve malformed negative or non-integer expiry keys
instead of deleting them as expired. A direct corruption predicate without a
dedicated index scans the entire reservation ledger on every reserve() and
usage() call, silently reintroducing O(active reservations) work ahead of the
bounded bucket aggregation.

The prototype now creates partial indexes containing only malformed expiry
keys in both ledgers. The same fail-closed predicate can then inspect the
small invalid-key index rather than traversing every valid reservation.
Existing corruption fault-injection tests still require malformed evidence to
survive and the transaction clock to roll back; a query-plan regression
requires SQLite to select each partial index. This bounds the corruption
check by the number of invalid records, not by active reservation count. It
does not bound the cost of an actual corrupted index containing many invalid
rows, nor replace the full consistency audit.


## Preserve malformed reservation payloads during expiry cleanup

The expiry sweep now validates the reservation payload before deleting expired
reservation rows. Previously, it preserved malformed expiry keys but could
still erase a reservation whose expiry was valid while its principal identifier,
row count, or identifier-byte count had been corrupted (for example, after
CHECK constraints were bypassed). That would destroy diagnostic evidence before
the explicit consistency audit or release path could inspect it.

A partial index contains only reservations with an invalid principal
identifier (non-text, empty, over 256 characters, or containing NUL), a
non-integer/negative row count, or a non-integer/negative identifier-byte
count. The purge routine probes that index before either expiry DELETE and
fails closed with `corrupt_bucket_ledger`. The surrounding transaction rolls
back logical-clock advancement and leaves the malformed reservation intact.
A query-plan regression requires SQLite to use the partial index, so the
corruption probe does not scan the ordinary valid reservation population on
every admission/usage call.

Seven fault-injection cases cover empty/oversized/NUL-containing principal
identifiers and negative/text counters; each exercises both `usage()` and
`reserve()`, verifies row preservation, and checks clock rollback. A separate
query-plan test covers the partial-index lookup. This protects the expiry
cleanup boundary only; it does not replace the full read-only consistency audit
for plausible positive counter drift, nor does it make the prototype production
ready. Repository pytest/Ruff and exact-head CI are still required.


## Reject NUL principal identifiers at admission

The reservation API now rejects principal identifiers containing an embedded NUL before opening a database transaction. This matches the persisted-ledger corruption predicate used by expiry cleanup: otherwise a newly admitted NUL-bearing identifier would be stored successfully, then cause subsequent `usage()` or `reserve()` calls to fail closed while the malformed reservation remained live. A regression verifies rejection leaves both reservation and aggregate ledgers empty. This is a narrow input-invariant correction; it does not alter identifier normalization or authorization semantics.


## Long-reader, journal-mode, and checkpoint contention probe

Added `benchmarks/benchmark_sqlite_reader_checkpoint_contention.py` and
`tests/test_sqlite_reader_checkpoint_contention.py`. The harness crosses
both admission designs (reservation-row scan and TTL buckets) with DELETE and
WAL journal modes. Each case opens independent writer-store instances, pins
one SQLite read transaction before the writers start, then runs paired
reserve/release operations. It reports separate reserve/release p50/p95/p99/max,
SQLITE_BUSY outcomes (using primary result-code classification), WAL bytes
while the reader is open, passive-checkpoint frame counts during the reader,
and a truncate-checkpoint result after the reader closes.

The probe is deliberately small and synthetic. It checks that any reservation
not released during contention is cleaned up after the reader closes, then
requires final usage to be exactly zero; the bucket design also runs its
full consistency audit. It does not claim a stable checkpoint-starvation
threshold, production throughput, multi-process behavior, or multi-host
safety. A longer-duration reader/checkpoint sweep and process-level load test
remain follow-up work.

Expected qualitative distinction, to be verified by running the checked-in
harness: WAL should permit writer commits while the read snapshot is pinned,
but checkpoint progress can be constrained by that reader; DELETE journal mode
can make writer commit wait for the reader and surface SQLITE_BUSY at the
configured timeout. Actual outcomes depend on SQLite build, filesystem, and
timing; no numeric result is asserted in this note.


### Isolated SQLite lock/checkpoint sanity run (not the checked-in harness)

A separate in-memory orchestration scratch experiment used SQLite 3.46.1, a
pinned read transaction, three writer threads, 20 insert attempts per thread,
and a 10 ms busy timeout. DELETE journal mode committed 0/60 writes and
reported 60 SQLITE_BUSY outcomes while the reader remained open. WAL committed
57/60 writes, reported 3 SQLITE_BUSY outcomes, and grew the WAL to 234,872
bytes. A passive checkpoint during the pinned reader returned
`(busy=0, log_frames=57, checkpointed_frames=0)`; after closing the reader,
a TRUNCATE checkpoint returned `(0, 0, 0)`.

This supports the qualitative lock/checkpoint hypothesis for a simple SQLite
table: WAL allowed concurrent commits but the pinned reader prevented frame
checkpointing in this run; DELETE mode blocked commits until the reader ended.
It is not a run of the checked-in admission prototypes or benchmark, does not
compare reservation-scan vs bucket implementation costs, and is not a
throughput/capacity result. The checked-in harness still requires exact-head
CI and execution before its own output can be treated as validated.


## Reject premature bucket expiry before cleanup

Agent 8 review identified a fail-open case: if a bucket expiry is corrupted to
an earlier second than its still-live reservation, deleting due buckets before
checking correspondence removes quota usage while leaving the reservation
row live. A subsequent admission can then overbook the quota.

The purge path now validates the exact aggregate mapping for the *expired
range* before deleting either ledger. It reads reservations with
`expires_at <= now` through the expiry index, builds global and per-principal
expected counters with Python integers, and compares them with all due bucket
rows. Missing, extra, mis-keyed, or counter-mismatched due buckets raise
`corrupt_bucket_ledger`; the enclosing `BEGIN IMMEDIATE` rolls back the
logical-clock advance and preserves both ledgers. The check is proportional
to the expired reservation set that cleanup already has to process, not the
entire live reservation population. It does not detect coherent corruption
that changes both reservation and bucket records identically; the explicit
full-ledger audit remains necessary for that class of drift.

Regression coverage moves either the global or principal bucket from expiry
160 to 99 while its reservation remains live, then requires both `usage()`
and `reserve()` to fail closed without changing the reservation, corrupted
bucket, or logical clock. An isolated SQLite scratch check passed for both
scope variants and confirmed that a valid expired reservation/bucket pair is
still reclaimed. This scratch check is not repository pytest or exact-head CI.


## Correct contention benchmark outcome conservation

Static review of the checked-in long-reader harness found inconsistent outcome keys: the worker wrote a combined `busy`/`errors` key, while aggregation expected separate `reserve_busy` and `release_busy` counters. The pass predicate also read an `attempts` key that was never added to the aggregated outcomes. The corresponding test asserted the old combined key. As a result, the checked-in benchmark could fail during aggregation instead of producing a valid matrix result.

The harness now classifies every reserve and release outcome independently: successful operations, `SQLITE_BUSY`, and non-BUSY errors. It exports aggregate `attempts` and `errors` fields and checks two conservation equations: reserve attempts equal successful reservations plus reserve BUSY plus reserve errors; successful reservations equal successful releases plus release BUSY plus release errors. The focused test asserts these equations and requires zero errors and empty final accounting.

This is a static correction to the benchmark's accounting contract. The repository test and full benchmark have not yet been executed in this environment; no runtime pass or performance result is claimed. Exact-head CI remains the required validation gate.


## Bounded hot-path scope-corruption guard

A review found that relabelling one active primary bucket from scope `g` to a
different valid scope made bounded global usage silently report zero. The
prototype now maintains an independent shadow bucket table keyed by the same
`(scope, expires_at)` pair. Reserve, release, and expiry cleanup update both
copies in the same `BEGIN IMMEDIATE` transaction. Before returning bounded
usage or admitting a reservation, the hot path compares the requested scope's
primary and shadow bucket rows across the at-most-900-second TTL domain. A
missing, added, or scope-relabelled row in either copy fails closed without
advancing the logical clock or mutating either ledger.

The expiry purge compares both bucket copies with the reservation-derived
expired slice before deleting rows. The explicit `audit_consistency()` still
compares each copy against the full reservation source of truth.

This is defense against single-ledger drift, not arbitrary coordinated
corruption: an out-of-band writer that coherently changes both bucket copies
can still require the full O(active reservations) audit to detect. The shadow
table adds write and storage amplification and is a research design option,
not a production-ready integrity guarantee. No production code or automatic
repair policy is introduced.


## Final-release corruption guard

A focused adversarial review found that release() previously checked only that
bucket counters were at least as large as the reservation being removed. When
the reservation was the final snapshot in a bucket, a corrupted positive
remainder in rows or id_bytes could therefore survive the decrement with
snapshots = 0. The transaction would commit a ledger state that the bounded
reader and explicit consistency audit subsequently reject.

The release path now requires exact equality of rows and id_bytes when
snapshots == 1, before deleting the reservation or mutating either scope.
A four-case regression matrix covers global/principal buckets and both
aggregate dimensions; each case requires the operation to fail closed and
preserve both reservation and bucket rows.

This guard closes only the final-reservation remainder case. It does not make
bounded hot-path reads detect arbitrary coordinated corruption across multiple
reservations; the full-ledger audit remains the integrity check for that class
of drift. The new regression has been committed but not executed in this
connector-backed batch. Exact-head CI and independent review remain pending.


## Validate persisted reservation TTL during release and audit

A further adversarial review found that release() and audit_consistency() checked
that a persisted expiry was an integer and nonnegative, but did not verify the
reservation's bounded TTL against the persisted logical clock. A coherently
modified reservation and both matching bucket keys could therefore pass the
cross-ledger equality check; release() would consume the corrupted record and
the audit could report success.

Both paths now require a logical-clock row and enforce expiry greater than
last_now and no more than MAX_TTL_SECONDS beyond it for each persisted
reservation. This uses the logical clock, not wall-clock time, so an audit does
not invent a new time boundary. A regression moves a reservation and both
bucket rows beyond the 900-second domain while preserving their internal
agreement, then requires release and audit to fail without mutation.

This is a research-prototype integrity guard. No repository pytest, Ruff,
benchmark, or exact-head CI result is claimed.

## Reject embedded-NUL principal IDs on every persisted-ledger path

A targeted review found that admission and expiry cleanup rejected embedded-NUL
principal IDs, but release() and the explicit audit_consistency() scan did not
apply the same invariant. A CHECK-bypassed or externally corrupted row could
therefore be consumed by release or accepted by the audit if its principal
bucket key matched. Both paths now reject NUL-bearing IDs (and apply the same
256-character bound) before any mutation or successful audit result.

Regressions seed an actual embedded NUL in persisted reservation data. The
release case requires the reservation and global bucket to remain unchanged;
the audit case also relabels the principal bucket consistently, proving that
the identifier invariant itself—not merely a bucket mismatch—causes rejection.
The admission regression now uses an actual NUL character rather than a
backslash-escaped text sequence. These changes are static code/test updates;
no local pytest, Ruff, benchmark, or CI result is claimed.


## Correlated aggregate-copy corruption boundary

The primary bucket table and shadow guard table are compared on the bounded
admission path. This detects a one-sided missing, relabelled, or drifted bucket,
but agreement between the two copies is not proof that either matches the
reservation source of truth. A coordinated fault that undercounts the same
scope/expiry bucket in both aggregate tables can leave the two copies equal
while omitting live reservations. The bounded hot path cannot detect that
class without deriving totals from reservation rows; the full
`audit_consistency()` scan does detect it.

A focused regression now corrupts both aggregate copies to the same plausible
under-count while leaving two reservations intact, then verifies that the
read-only audit rejects the state and does not repair any ledger. This is an
important threat-model boundary: the shadow table is a differential corruption
check, not an independent trust anchor against correlated writes or a
compromised database writer. Do not treat this prototype's bounded read as a
complete integrity proof or use it as production authorization/quota
enforcement without a separately designed integrity and recovery model.

The regression is committed but has not been executed in this connector-only
batch. Exact-final-head CI, local tests/Ruff, benchmark execution, and
independent review remain unverified.


## Validate direct contention-benchmark calls

The command-line parser already constrained worker count, operation count,
timeout, and journal mode, but the imported `run_benchmark()` function did
not repeat those checks. Direct callers could therefore bypass the documented
bounds; notably, an arbitrary journal-mode string was interpolated into a
SQLite PRAGMA statement. The callable now independently validates exact
integer types and ranges, finite positive numeric timeout values, and the
allow-listed `delete`/`wal` modes before creating workers or opening the
database. This keeps CLI and imported-call contracts aligned and prevents
untrusted mode text from reaching the PRAGMA interpolation.

Parameterized regressions cover bool-as-int values, out-of-range counts,
non-finite/oversized timeouts, and a SQL-shaped journal-mode string. These
changes are committed as research-prototype hardening; repository tests,
Ruff, benchmark execution, and exact-head CI remain unverified until run.



## Explicitly reproduce correlated-ledger over-admission

The shadow aggregate table is not an independent integrity authority when the
same storage fault can rewrite both copies. A new adversarial regression now
pins the concrete quota consequence: with a global snapshot limit of two and
two live reservations, changing both global aggregate copies to the same
one-reservation under-count makes the bounded `reserve()` path accept a third
reservation. The full reservation-derived audit detects the resulting drift,
but only after the admission has already exceeded the configured limit.

This test intentionally asserts the unsafe acceptance so that the prototype's
current guarantee cannot be misread as fail-closed under correlated database
corruption. It is a threat-model characterization, not an accepted product
behavior or a passing security control. The prototype is not suitable as the
sole production authorization/quota enforcement mechanism where out-of-band
or correlated database writes are in scope.

A production design must choose and validate an explicit trust boundary. If
correlated database corruption is in scope, admission needs an integrity
authority independent of both aggregate copies (for example, a separately
protected authenticated ledger) or a source-of-truth verification performed
atomically before admission. The latter restores reservation-scan cost and
must be measured rather than presented as a bounded hot path. Periodic
post-admission audits alone detect damage but cannot prevent the first
over-admission. No production mitigation is implemented by this research
prototype.

The new regression is committed but has not been executed in this
connector-only batch. Repository pytest/Ruff, benchmark execution, exact-head
CI, and refreshed independent review remain unverified.
