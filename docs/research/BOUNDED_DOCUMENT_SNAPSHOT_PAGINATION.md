# Bounded snapshot pagination: research prototype

## Question

The live keyset contract in the adjacent pagination mutation study correctly re-evaluates workspace and authorship visibility on every page, but it is not a point-in-time result set. Exports and audit workflows sometimes need stable membership/order without holding a SQLite read transaction open across browser requests.

## Candidate design

1. At snapshot creation, materialize an ordered list of resource IDs for one workspace, principal, and canonical filter fingerprint.
2. Enforce a hard maximum of 10,000 IDs, a UTF-8 identifier payload budget of 1 MiB, and a TTL no greater than 15 minutes.
3. Keep the manifest server-side. The client receives only a compact HMAC-authenticated cursor containing snapshot ID, next raw offset, scope digest, version, and expiry.
4. On every page, re-check workspace/principal/filter binding, cursor signature, expiry, and current resource visibility. Revoked or deleted resources are skipped; new resources are not added.
5. Advance the cursor over the frozen ID sequence, not over the filtered visible result. This prevents a revoked ID from causing repeated scans or unstable page boundaries.
6. Clients MUST continue while `next_cursor` is non-null, even when the current page contains zero visible items. An empty page is not end-of-results; the raw membership window may contain only deleted or newly unauthorized IDs while later snapshot members remain visible.

The 1 MiB limit applies only to the sum of UTF-8 resource-ID payload bytes. It excludes Python object overhead, tuple/list pointers, SQLite row/index overhead, manifest metadata, allocator fragmentation, and concurrent snapshots. It is a research guardrail, not a measured memory or storage budget.

## Semantics

| Change after snapshot creation | Result |
| --- | --- |
| New resource | Not included |
| Existing resource deleted | Skipped |
| Visibility/authorship revoked | Skipped on next page; a page may be empty while later members remain |
| Resource content edited | Current content may be observed unless content versions are also frozen |
| Filter or principal changes | Snapshot rejected |
| Snapshot TTL expires | Snapshot rejected |

This is intentionally **membership/order snapshotting**, not a content snapshot. A true content snapshot would need immutable version IDs or copied payloads and materially different storage/cost limits.

## Prototype evidence

The standard-library-only probe in benchmarks/prototype_bounded_document_snapshot.py models a frozen manifest, 10,000-row cap, 1 MiB UTF-8 identifier-byte cap, strict type checks, HMAC cursor, scope binding, expiry, and per-page current-visibility filtering. Focused tests cover insert exclusion, deletion/revocation, cross-scope replay, tampering, expiry, duplicate/oversized membership, multi-byte identifier expansion, Python bool-as-int rejection, and an all-invisible raw page followed by a later visible page. The cursor is the continuation signal: clients must not stop merely because `items` is empty.

The additional byte budget closes a gap in a row-count-only bound: 10,000 identifiers each at the 256-character limit can consume multiple MiB when represented as multibyte UTF-8. The check is deterministic over encoded identifier payload, not a proxy for actual RSS or full persisted size.

## Trade-offs and production gates

- Storage is O(N) IDs per active snapshot; enforce global/per-principal quotas, TTL cleanup, and backpressure before production. The per-snapshot byte cap does not bound aggregate storage.
- Snapshot creation must run the original workspace/authorship predicates in one short database transaction; do not hold a transaction across HTTP requests.
- Every page must re-authorize the principal and re-check current visibility. A signed cursor is integrity, not authorization.
- Store immutable source version IDs if exports require content consistency; otherwise explicitly label the contract as membership/order only.
- Bind to a canonicalized, server-derived filter representation. Never trust a client-supplied digest as proof of authorization.
- Use cryptographically random snapshot IDs, key rotation/versioning, constant-time MAC verification, and atomic one-time consumption only if the product requires non-replayable cursors.
- Add cancellation, snapshot quota, cleanup, and crash-recovery tests. A process-local dictionary is not a production store.
- Compare live keyset and bounded snapshots under realistic row counts, concurrent mutation, workspace sizes, and storage pressure before selecting a default.

## Limits

Synthetic in-memory Python model only. It does not execute production SQLite queries, migrations, routes, ACL checks, or multi-process storage. HMAC key handling and manifest persistence are illustrative. No latency, memory, or production capacity claim is made.

## SQLite WAL implications (source-backed)

SQLite WAL readers retain the database snapshot established when their read transaction starts. A long-running reader can prevent a checkpoint from advancing past pages still needed by that reader; WAL also relies on shared-memory coordination and is not supported across hosts on a network filesystem. Therefore the production creation path should materialize the ordered ID manifest in one short read transaction and close it before returning the first HTTP response. Subsequent page requests should use short independent reads for current authorization/visibility checks rather than retaining the original transaction. This reduces long-reader checkpoint pressure, but does not make the manifest a content snapshot or make a local WAL database suitable for multi-host shared storage.

Sources: [SQLite isolation](https://www.sqlite.org/isolation.html) documents WAL snapshot isolation; [SQLite WAL](https://www.sqlite.org/wal.html) documents checkpoint behavior, same-host coordination, and the effect of long-running readers.

## Synthetic traversal benchmark (R384)

Run `python benchmarks/benchmark_bounded_document_snapshot.py` for a standard-library matrix over 1,000/10,000 IDs, page sizes 25/50/100, visibility ratios 100%/50%/10%/1%/0%, and 30 repetitions. It reports manifest creation time, full traversal p50/p95, per-page latency summaries, raw page count, empty-page count, visible count, and UTF-8 ID bytes. Narrow the matrix with `--rows`, `--page-sizes`, `--visibility`, and `--repeats`; for example:

```bash
python benchmarks/benchmark_bounded_document_snapshot.py --rows 1000 --page-sizes 25 100 --visibility 1.0 0.1 0.0 --repeats 3
```

The default 30 repetitions provide a less fragile empirical tail estimate than five samples (where p95 collapses to the maximum). Reported p95 values use the nearest-rank definition (`ceil(n * 0.95)`), avoiding the upward rank shift caused by applying the percentile to `n - 1`. For more stable percentile estimates, use `--repeats 100` or higher on a controlled host; the harness accepts 1–1,000 repetitions and rejects values outside that range. There are deliberately no timing assertions because shared CI runners are noisy.

The deterministic visibility distribution includes sparse and all-invisible windows; traversal is cursor-driven, so empty pages do not terminate the scan. The fixed HMAC key and in-memory manifest are benchmark fixtures only. Results measure Python-model overhead, not SQLite query plans, persistence, RSS, concurrent workspaces, network latency, or production capacity. Production comparison must separately measure persistence/cleanup, current-visibility query cost, aggregate quota pressure, and concurrent snapshot churn.

## Aggregate heap amplification probe (R411)

Run `python benchmarks/benchmark_bounded_snapshot_memory.py` to measure `tracemalloc` retained and peak allocations for independent manifests at 1/5/10 concurrent snapshots and 1,000/10,000 IDs per snapshot. The report includes UTF-8 identifier payload bytes, traced retained/peak bytes, and their ratio. Identifiers are unique per snapshot so aggregate concurrency is not hidden by shared string objects.

These measurements are interpreter- and workload-specific. `tracemalloc` does not equal process RSS and may omit native allocator, SQLite, OS page, fragmentation, and other-process costs. The result is evidence that an identifier-payload cap is not an aggregate heap quota, not a production capacity number. Production still needs global and per-principal admission quotas, reservation/release semantics, TTL cleanup, and backpressure; those controls must be measured with the actual persistence backend and workers.

## Tracer ownership follow-up (R412)

The memory probe now detects whether `tracemalloc` is already active. It stops tracing only when it started the tracer itself. If a caller already owns an active tracing session, the probe preserves it and reports `peak_traced_bytes: null`, because obtaining an isolated peak would require resetting the caller's peak counter and mutating caller state. Retained traced bytes remain a process-wide delta in that case and may include allocations from concurrent work; use an isolated process for clean measurements.


## Aggregate admission quota prototype (R418)

The memory probe demonstrates that a per-snapshot identifier-byte cap does not bound aggregate live manifests. `benchmarks/prototype_snapshot_admission.py` adds a separate process-local admission ledger with atomic, lock-protected reservations across global and per-principal snapshot-count, row-count, and identifier-byte limits. Reservations count immediately and are reclaimed on explicit release or expiry. The focused tests cover global/per-principal rejection, release idempotence, expiry reclamation, strict bool-vs-int validation, and 32 concurrent contenders against a five-reservation principal quota.

This prototype deliberately does not claim durable or multi-process safety. A production implementation must place reservation accounting and manifest lifecycle in a shared transactional store, make reserve/manifest-create/release crash-safe, and define cleanup/reconciliation for abandoned reservations. The in-process lock only proves that threads sharing one Python object cannot overbook its counters. It does not coordinate workers or hosts.


## Reservation TTL boundary follow-up (R421)

The aggregate admission prototype now rejects reservations whose expiry is more than 900 seconds after the supplied admission time, matching the bounded snapshot prototype's 15-minute maximum TTL. Without this check, a caller could reserve quota for an arbitrarily distant expiry and pin global/per-principal capacity long after the intended snapshot lifetime. The regression suite covers both the exact 900-second boundary (accepted) and 901 seconds (rejected). This is still a caller-supplied-clock, process-local research model: production must derive time and expiry server-side and persist reservation/snapshot lifecycle atomically. No production quota policy is established by this prototype.

## Admission accounting follow-up (R422)

The process-local admission probe now maintains global and per-principal counters incrementally instead of rebuilding aggregate row/byte totals from every active reservation on each admission. Reservation creation and release update the same counters while holding the existing lock; expiry reclamation decrements them through the same path. The regression suite checks mixed-principal accounting across explicit release and expiry, in addition to the existing concurrent admission test.

This removes repeated aggregate summation and temporary active-reservation tuples, but it does **not** make the full admission operation O(1): the current expiry sweep still scans the reservation map to discover all expired entries. A production shared store should use an indexed expiry query (for example, an indexed expires_at column) and perform quota-counter updates, manifest creation/deletion, and reservation state changes in one transaction. A process-local heap/index would need bounded stale-entry cleanup and crash recovery before it could be treated as a durable design. The prototype remains single-process research code; no performance benchmark or production capacity claim is made.


## Cursor membership binding follow-up (R424)

A cursor now authenticates the SHA-256 digest of the exact ordered resource-ID membership in addition to snapshot ID, scope, offset, version, and expiry. This closes a replay ambiguity in the research model: if two manifests were accidentally assigned the same snapshot ID and shared the same scope and expiry, a cursor from one manifest could otherwise be accepted by the other and continue at an offset in a different ID sequence. create_snapshot computes the digest from a canonical UTF-8 JSON representation of the ordered ID tuple; cursor verification compares it to the server-side manifest before using the offset.

The focused regression creates two manifests with the same explicit snapshot ID, scope, and expiry but different ordered memberships, then verifies that a cursor from the first is rejected against the second. This is defense in depth, not a replacement for cryptographically random unique snapshot IDs or server-side immutable manifest storage. No production route, persistence, or authorization code is changed.


### Cursor membership replay fix R425 — 2026-12-26
- Refreshed independent review caught that cursor decoding validated the membership digest's type but the page-read comparison did not compare it with the server-side manifest. The same-ID/scope/expiry replay regression therefore exposed a real fail-open path.
- `read_snapshot_page()` now rejects a cursor when its authenticated `membership` digest differs from `manifest.membership_digest`, using the existing `cursor_snapshot_mismatch` failure. This binds the continuation token to the exact ordered ID membership, not only the snapshot label and scope.
- The same exact-head CI run also reported Ruff I001 in the admission prototype's import block; the dataclass import is now placed in Ruff's expected order. Other repository-wide lint findings are outside this PR's changed files.
- The focused regression already exists; validation must be rerun on the resulting exact head. No local pytest/Ruff execution is claimed.


### Agent 5 CI follow-up R426 — exact-head lint findings (2026-12-26)
- Exact-head CI run #52008819590 for HEAD `ef4a37fbde31a74c28ca4ba680eac0edf1799159` completed FAILURE at repository-wide Ruff Lint (24 findings). The run confirms no finding in the cursor prototype or its focused regression test. One finding remained in this PR's `benchmarks/prototype_snapshot_admission.py`: I001. The remaining 23 findings are outside this PR's changed files.
- Ruff's emitted diff requires plain standard-library imports (`import secrets`, `import threading`) before the separate `from dataclasses import dataclass` import. Applied that exact grouping; the previous attempted order was incorrect.
- JavaScript syntax, pytest, Python dependency audit, wheel/sdist build, package smoke tests, and WCAG audit were skipped after lint failure. No downstream validation or full CI PASS is claimed.
- Correction commit: `4abf80c5c1d19544e25019989ace6b8d259c7b98`. The next exact-head CI result is required to validate it. No local Ruff/pytest execution is claimed.
- No unrelated lint files were changed. Keep PR #2784 Draft/HOLD pending exact-final-head full CI SUCCESS, Agent 4 reconciliation of the diverged branch/shared Outbox probe, and refreshed Agent 8 review. `BOARD.md` remains untouched due concurrent PR edits; no merge, CI dispatch/rerun, main/foreign-branch, production, deployment, or release changes.


## Shared SQLite admission prototype (R427)

The process-local `SnapshotAdmission` demonstrates thread safety only when callers share one Python object. `benchmarks/prototype_sqlite_snapshot_admission.py` adds a file-backed alternative: each operation opens an independent SQLite connection, obtains a writer reservation with `BEGIN IMMEDIATE`, expires stale reservations, calculates global and per-principal count/row/UTF-8-byte usage, and inserts or releases the reservation in the same transaction. This lets independent threads or processes using the same database serialize the check-and-reserve critical section instead of racing on separate in-memory counters.

The focused tests cover independent store instances, 32 concurrent connections competing for a five-snapshot principal quota, global and per-principal byte limits, expiry reclamation, idempotent release, and persistence across store reconstruction. The local research validation for this batch ran the focused suite: **10 passed**; Python bytecode compilation succeeded. Repository Ruff/CI remains separately gated.

Important limitations: the prototype's aggregate `SUM` queries scan live reservation rows, so correctness does not imply constant-time admission. `BEGIN IMMEDIATE` serializes writers and can become a contention point; SQLite still has one writer at a time. A production design should consider transactionally maintained global/principal counters, indexed expiry reclamation, explicit busy/backoff policy, and atomic coupling of reservation, manifest creation, and release. The caller-supplied `now` is test injection; production time must be derived server-side. A file-backed database is required because the implementation opens a fresh connection per operation; `:memory:` is rejected. This does not provide multi-host shared-storage coordination, distributed quotas across independent database files, or crash-safe coupling to a separate manifest store. Keep the process-local and SQLite variants as alternatives to benchmark against the actual persistence topology; do not infer production readiness from this probe.


## Cross-process admission contention (R428)

The SQLite admission regression suite now includes an OS-process contention case in addition to the existing 32-thread/connection case. Eight independently spawned Python processes open separate SQLite connections, synchronize at a barrier, and compete for a principal quota of three reservations. The assertion requires exactly three accepted reservations and verifies the persisted aggregate through a newly opened observer instance. This specifically exercises SQLite's cross-process writer serialization; the thread test alone could not establish that property.

This is a deterministic correctness regression, not a throughput benchmark. It does not characterize lock-wait tail latency, busy-timeout behavior under sustained contention, filesystem durability, power-loss recovery, or multi-host operation. The SQLite database must remain on a supported local filesystem with same-host coordination; a network filesystem or multiple hosts require a different shared transactional store. The production design must also make server-derived expiry and manifest creation/release atomic.


## SQLite admission contention benchmark (R429)

Run `python benchmarks/benchmark_sqlite_snapshot_admission.py` to compare 1/2/4/8 independent OS processes reserving against one local SQLite file. Each process opens independent connections and performs a configurable number of fixed-size reservations. The report includes accepted operations/second, reservation latency p50 and nearest-rank p95, maximum latency, lock/IO failures, persisted aggregate usage, WAL size before/after a TRUNCATE checkpoint, and `PRAGMA integrity_check`. Use `--workers 1 2 4 8 16`, `--operations 500`, `--timeout 10`, or `--journal-mode delete` to vary the experiment.

The harness deliberately leaves reservations active during the run, so the existing aggregate `COUNT/SUM` queries operate over a growing live set. It therefore exposes both writer serialization and the current O(active reservations) accounting cost. It is a synthetic local-filesystem comparison, not a production sizing exercise. Process scheduling, Python startup, SQLite lock waits, and checkpoint behavior are included in observed wall time; no network, HTTP, ACL, real manifest payload, power-loss, crash-recovery, or multi-host behavior is modeled. Compare journal modes only on the same controlled host and filesystem, repeat runs, and preserve the JSON output with environment details before drawing conclusions. A benchmark result must not be used to select a production quota or deployment topology without measurements against the actual persistence and workload.

## Benchmark result-integrity follow-up (R430)

The SQLite contention benchmark now fails closed when its reported throughput does not reconcile with durable ledger state. A PASS requires every attempted reservation to be accepted, no per-operation or worker-level errors, successful worker exits, one result payload per worker, matching persisted reservation/row/UTF-8-byte totals, and `PRAGMA integrity_check = ok`. The output exposes each consistency check, missing worker-result count, worker exceptions, and process exit codes.

Worker setup/barrier failures are now returned as structured degraded results where possible. The parent drains worker results while processes are active, detects workers that exit without returning a result, and terminates workers that exceed the bounded overall deadline. This prevents a missing child result from being mistaken for a successful partial run and improves failure diagnosis.

This is harness correctness hardening, not a performance result. No local benchmark, Ruff, or repository pytest execution is claimed in this update. Exact-head CI and refreshed independent review remain required; the branch still needs Agent 4 reconciliation of its shared Outbox path and divergent ancestry. The benchmark remains synthetic and local-filesystem-only.

### SQLite concurrency source cross-check (R430)
- SQLite documents that `BEGIN IMMEDIATE` starts a write transaction immediately and can return `SQLITE_BUSY` when another writer is active: https://www.sqlite.org/lang_transaction.html.
- WAL permits readers and a writer to proceed concurrently, but still permits only one writer at a time; WAL shared-memory coordination is same-host and is not supported across network filesystems. Long-lived readers can also prevent checkpoints from completing: https://www.sqlite.org/wal.html.
- These documented constraints support the benchmark's narrow interpretation: it measures contention among independent local processes contending for one SQLite writer, not scalable parallel write throughput or multi-host admission. The checkpoint/WAL measurements are diagnostic only and do not establish durability or production suitability.


## Benchmark input hardening (2026-12-26)

The SQLite admission prototype and its contention benchmark reject non-finite lock timeouts (NaN, positive infinity, and negative infinity) as well as zero/negative values. A non-finite timeout is not a meaningful bounded wait: allowing it through can fail later inside the SQLite connection layer or produce platform-dependent behavior. Focused parameterized regressions cover all three non-finite values. This is input validation only; it does not establish contention performance or change the research-only/local-filesystem scope.


## SQLite integer and timeout boundary follow-up (R432)

The SQLite-backed admission prototype now validates every integer that will be persisted or bound into SQLite against the signed 64-bit SQLite INTEGER range. This includes quota limits, requested row/byte counts, and the injected clock/expiry values. Previously, arbitrarily large Python integers passed the prototype's type/range checks but could raise a low-level `OverflowError` only when bound to SQLite; aggregate `SUM` could also encounter SQLite's signed-integer limit. The prototype now rejects out-of-range values as explicit `ValueError` input failures before opening a transaction.

Timeout normalization also catches conversion overflow for very large Python integers and rejects booleans and non-numeric values, while retaining the existing finite-positive requirement. Regressions cover the largest representable SQLite integer boundary, one-above-maximum inputs, non-finite and oversized timeouts, invalid usage clocks, and oversized quota limits.

This is input-boundary hardening for the research prototype, not a production quota policy. A production implementation must still derive time server-side, enforce application-specific practical caps far below SQLite's storage ceiling, and define durable reservation/manifest lifecycle coupling. No production source, schema, route, or API was changed. No local pytest/Ruff or benchmark result is claimed; exact-head CI and refreshed independent review remain required.



## Shared SQLite quota-policy consistency (R433)

The SQLite admission ledger now persists a SHA-256 fingerprint of its canonical quota-limit configuration in a singleton policy row. The first instance establishes the policy under `BEGIN IMMEDIATE`; subsequent instances opening the same database must present the same six quota limits or initialization fails with `quota_policy_mismatch`. This prevents two processes sharing one ledger from silently applying different global/principal snapshot, row, or identifier-byte ceilings during configuration drift (for example, a rolling deployment with inconsistent environment configuration).

A regression opens one database with a principal snapshot limit of five, verifies that a second instance configured for six is rejected, and confirms that a fresh instance using the original policy can still reserve, inspect, and release successfully. The policy fingerprint is integrity/consistency metadata, not authentication: it does not protect the database from a writer that can alter the SQLite file. It also does not coordinate different database files or replace a centralized policy/configuration rollout.

This change is limited to the research-only prototype, its focused test, and this note. No production API/schema/runtime or deployment behavior changed. No local pytest/Ruff or benchmark result is claimed; exact-head CI and refreshed independent review remain required.


## Reservation TTL boundary regression (R434)

The shared SQLite admission regression suite now checks the exact 15-minute reservation TTL boundary: 900 seconds is accepted, while 901 seconds and a zero-length reservation are rejected with `invalid_expiry`. This makes the intended inclusive upper bound and exclusive lower bound explicit rather than relying only on an over-limit example.

This is a test-only contract clarification. No production source, schema, API, or runtime behavior changed. The new regression has been committed to the existing Agent 5 research branch; exact-head CI must validate it. The branch remains divergent from live `main`, and Agent 4 retains shared Outbox/ancestry reconciliation. `BOARD.md` remains untouched because concurrent PR edits make a safe append unavailable.


## SQLite aggregate integer-overflow guard (R435)

The shared SQLite admission prototype now treats an unrepresentable aggregate `SUM(rows)` or `SUM(id_bytes)` as a quota rejection (`QuotaExceeded("aggregate_usage_overflow")`) instead of leaking SQLite's raw `OperationalError`. Each stored reservation value and each configured ceiling is individually constrained to SQLite's signed 64-bit INTEGER range, but the sum of multiple valid rows can still exceed that range. Since every configured aggregate ceiling is at most the signed 64-bit maximum, an overflowing aggregate necessarily exceeds the configured policy; failing closed is therefore correct.

The regression seeds two individually valid, unexpired reservations whose row total exceeds the SQLite integer range, attempts another reservation, verifies the normalized quota rejection, and confirms no third reservation was inserted. The handler intentionally converts only SQLite's explicit `integer overflow` operational error; lock, I/O, and other database failures continue to propagate rather than being mislabeled as quota exhaustion.

This is a research-prototype robustness fix, not a production persistence or capacity claim. The usage-reporting method still exposes SQLite aggregate behavior directly and may need a separately designed bounded/saturating reporting contract if adversarial or corrupted ledgers are in scope. No production source, schema, route, API, or runtime behavior changed.


## Bounded-cost admission accounting follow-up (R437)

The exact Python integer scan added for SQLite aggregate correctness is portable across SQLite versions, but it holds the `BEGIN IMMEDIATE` writer reservation while visiting every active reservation. Its admission cost is therefore O(active reservations), and the critical-section duration grows with aggregate cardinality. The existing contention benchmark intentionally exposes this cost, but does not yet compare an alternative accounting representation.

A candidate bounded-cost design is **expiry-bucketed counters**:

1. Keep the reservation table as the source of truth, with its indexed `expires_at` and `(principal_id, expires_at)` access paths.
2. Maintain transactional global counters keyed by integer `expires_at`, and principal counters keyed by `(principal_id, expires_at)`. Each bucket stores reservation count, rows, and UTF-8 identifier bytes.
3. Under the same `BEGIN IMMEDIATE` transaction, reserve increments the global and principal bucket matching the reservation's expiry and inserts the reservation. Release first reads the reservation's principal/expiry/weights, deletes it, and decrements those exact buckets only when the delete succeeds.
4. For admission at server-derived integer second `now`, sum only buckets with `expires_at > now`. Since every accepted reservation has an integer expiry in the inclusive range `now + 1` through `now + 900`, there can be at most 900 distinct live expiry buckets at that instant, independent of reservation count. Global and per-principal accounting are therefore O(TTL-seconds) rather than O(active reservations).
5. Delete zero-valued buckets and expired buckets transactionally. Reconciliation must compare counters with the reservation source of truth offline or in a bounded maintenance task; counters are derived indexes, not independent authority.

The 900-bucket bound depends on all of these invariants: expiry is an integer number of seconds; the 900-second TTL is enforced at every write boundary; production derives `now` from one trusted server clock; and every insert, release, expiry reclamation, and counter update shares one transaction. If callers can choose arbitrary expiries, use sub-second precision, bypass the admission API, or write inconsistent clocks, the bound and counter correctness do not hold.

The design intentionally trades an O(N) scan for bounded aggregation over at most 900 expiry keys, plus extra writes and index/storage overhead. It does not remove SQLite's single-writer serialization, and it does not make SQLite suitable for multi-host/network-filesystem coordination. A prototype should compare (a) current exact streaming scan, (b) expiry-bucketed counters, and (c) a plain aggregate query on SQLite versions where its overflow semantics are known. The benchmark matrix should include low/high active cardinality, many principals, expiry churn, release churn, 1/2/4/8/16 workers, both DELETE and WAL modes, and a deliberately delayed cleanup backlog.

Correctness gates for such a prototype: independent-process overbooking remains impossible; reserve/release/expiry are atomic with their counters; repeated release is idempotent; exact totals match a full source-of-truth scan after randomized operation sequences; policy mismatch still fails closed; and crash/reopen preserves counter invariants. Performance results must report p50/p95/max lock-hold and operation latency, active reservation count, bucket count, cleanup work, and integrity/reconciliation status. No implementation, benchmark result, or production recommendation is claimed by this design note.

## UTF-8 boundary follow-up (R456)

The identifier and scope validator now explicitly verifies UTF-8 encodability and normalizes unpaired Unicode surrogates to the prototype's field-specific `ValueError` contract. Python strings can contain lone surrogate code points even though they are not valid UTF-8 scalar sequences; previously, such values could escape later during `.encode("utf-8")` as a raw `UnicodeEncodeError`. The regression matrix covers resource ID, workspace, principal, filter fingerprint, and snapshot ID inputs.

This is input-contract hardening for the research model, not Unicode normalization: valid strings are preserved byte-for-byte, and no NFC/NFD canonicalization is introduced. No production route, persistence layer, or authorization policy is changed.
