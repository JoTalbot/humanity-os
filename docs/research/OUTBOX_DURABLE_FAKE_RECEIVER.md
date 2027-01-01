# Durable fake receiver — Outbox crash-window research

Decision: implement

## Purpose and boundary

This fixture closes one narrow gap in the Issue #3039 research matrix: the
receiver-side idempotency ledger now survives connection reopen and abrupt
process termination. It is deliberately a local SQLite fake, not a real
provider, independent failure domain, distributed receiver, or production
adapter.

## Contract exercised

- The deduplication identity is the pair (scope, idempotency key).
- A canonical JSON request digest is stored with the synthetic effect.
- Canonicalization accepts only JSON-compatible values, requires string object
  keys at every nesting level, rejects non-finite numbers and circular
  container references, and sorts keys. This prevents Python JSON's permissive
  coercions (for example, integer keys becoming strings) and recursive
  in-memory structures from being accepted as canonical requests.
- The effect row and deduplication result are one SQLite transaction.
- An identical retry returns the original effect ID.
- Reusing a key with a changed request fails closed.
- An identical retry also verifies the persisted canonical request bytes and deterministic effect ID before returning the stored result. Corrupted result material raises a dedicated integrity error and is never replayed as a valid acknowledgement.
- An injected SQLite trigger aborts the receiver insert; the transaction rolls back, leaves no effect/key row, and permits a subsequent safe retry with the same key.
- Different scopes are isolated.
- Multiple independent SQLite connections racing on one key converge on one row.
- Independent processes racing on one key converge on one row.
- An abrupt receiver-process exit immediately after transaction commit, while
  the SQLite connection is still open and before ACK observation, is recovered
  by reopening and replaying the same key.
- Scope and idempotency-key inputs must be non-empty ASCII text without embedded
  NUL; invalid identities fail before a transaction/write.
- The fixture uses WAL and synchronous=FULL; this is a test profile, not a
  certification of power-loss durability or any deployment filesystem.

## Failure window exercised

The restart regressions cover connection disposal and abrupt process exit after
the receiver commit but before acknowledgement observation. In the abrupt-exit
case, the child calls `os._exit(79)` inside the receiver context immediately
after `apply()` returns, so normal context-manager cleanup does not run and the
SQLite connection remains open at process termination. A fresh process reopens
the database and retries with the same key; the original effect ID is returned
and the durable effect count remains one. A separate eight-process race checks
that independent SQLite connections converge on one effect. These are local
process/storage tests, not network delivery or independent failure-domain
evidence.

## Reproduction

`pytest -q tests/test_outbox_fake_receiver.py`

## Limits / next acceptance work

This fixture does not yet orchestrate the complete local-journal + external
anchor + receiver protocol, kill worker processes at every boundary, or inject
storage/VFS failures beyond the deterministic SQL-trigger abort. The separate
retention-expiry regression below models one provider-retention failure mode,
but does not establish any real provider's TTL or behavior. It does not prove
the anchor is independent: both the journal and fake receiver are local SQLite
files. No production dispatch, retry, API, schema, or provider capability is
changed. Issue #3039 must remain open, and unknown outcomes must remain
quarantined unless a provider-specific contract supplies stronger evidence.

## Concurrent WAL backup/restore probe

The follow-up regression writes 80 independent receiver effects from a separate
thread while the SQLite backup API copies the live WAL database in one-page
increments. It then reopens the backup through a fresh receiver connection and
checks every restored row's request digest and deterministic effect identifier.
The restored snapshot may contain any committed prefix (the backup's snapshot
boundary is intentionally nondeterministic), but it must contain no partial or
internally inconsistent effect rows. The live source must eventually contain
all 80 effects.

This is a logical SQLite backup/restore consistency probe under concurrent
writers. It does not simulate filesystem/device power loss, corrupt WAL frames,
a broken VFS, storage-controller write reordering, backup-process termination,
or recovery on another machine. It is not a durability certification.

## Receiver idempotency retention expiry

A focused regression models a provider evicting its idempotency record
after its documented retention window. It maintains a separate, non-expiring
business-effect ledger, commits the first effect, removes only the deduplication
row to represent expiry, and replays the same (scope, key, request). The second
request is accepted as new and creates a second business effect while the
original remains. This demonstrates the duplicate-effect failure mode when
deduplication retention expires before retry/reconciliation has ended.

This is a controlled local simulation, not evidence that any particular provider
uses this policy. The acceptance contract must require a provider's documented
retention horizon to exceed the maximum retry/reconciliation horizon, or require
a separate durable operation-status lookup. Once the provider's deduplication
record may have expired, an old ambiguous operation must not be automatically
replayed based on key equality alone.

No provider TTL, delivery guarantee, or production retry behavior is inferred
from this local simulation.

## Abrupt process exit before receiver COMMIT

A complementary process-crash regression begins a SQLite write transaction,
inserts a receiver row, and terminates the child process with the transaction
still open and before COMMIT. A fresh process reopens the database and verifies
that recovery exposes no partial effect. It then retries the same identity,
commits exactly one effect, and verifies that a subsequent retry returns that
same effect ID.

Together with the post-COMMIT/lost-ACK scenario, this distinguishes the two
sides of the receiver transaction boundary: uncommitted writes are discarded
after process death, while committed writes remain discoverable by same-key
retry. This remains a local SQLite process-crash test; it does not simulate
power loss, storage-device failure, remote network delivery, or an independent
provider failure domain.

## Contention benchmark (new)

`python benchmarks/probe_outbox_fake_receiver.py --operations 2000 --workers 8`

The opt-in benchmark reports throughput, mean latency, p50/p95 operation
latency, and committed-effect counts for three synthetic workloads:

- `independent`: every operation has a distinct key and payload;
- `hot-key`: every worker contends on one identical key/payload (one effect
  must remain);
- `mixed`: approximately 10% of operations share one identical hot key and
  the rest use independent keys.

Each worker owns one persistent SQLite connection, avoiding per-operation
connection setup in the measured critical section. Each scenario uses a fresh
temporary database. The output includes expected and observed effect counts so
a throughput number cannot silently hide duplicate/lost effects.

This is a local microbenchmark, not a CI performance threshold. Results depend
on Python/SQLite versions, filesystem, CPU, worker count, and storage settings;
compare only runs on the same host/profile. It measures SQLite lock contention
and this fixture's transaction overhead, not a networked provider, power-loss
behavior, cross-machine consistency, or production Outbox throughput.


### SQLite concurrency interpretation

The benchmark's hot-key and independent-key workloads still serialize writes at
SQLite's single-writer boundary; WAL permits readers and a writer to proceed
concurrently, but it does not provide parallel simultaneous writers. WAL also
requires participating processes to share the same host and is not supported
for a database on a network filesystem. Treat these numbers as a local
single-host contention baseline, not evidence of horizontal scaling.

## Persisted replay-record integrity

A further regression injects corruption into the stored `result_json` and
`effect_id` fields after a successful commit. A same-key/same-request retry
must raise `ReceiverIntegrityError` rather than returning the stored value.
The receiver recomputes the canonical request digest from the persisted JSON
and independently recomputes the deterministic effect identifier from the
(scope, key, digest) tuple. This detects accidental or test-injected
inconsistency in the local record; it is not an authenticated MAC and does not
protect against an attacker able to rewrite all database fields coherently.


## Full coordinator abrupt process exit after receiver commit

A subprocess regression now runs the composed local journal/anchor/fake-receiver
coordinator and terminates with `os._exit(79)` at the
`after_receiver_commit` failpoint. The parent process reopens both SQLite
files, verifies the prepared/confirmed attempt history, reconstructs the
in-memory anchor tuple from that surviving journal history, and retries the
same operation. The receiver must return the original effect as a replay and
retain exactly one effect across repeated retries.

This closes the OS-process-termination gap at the final coordinator boundary;
the existing failpoint matrix covers the other ordering boundaries with
exception-driven restart. Important limitation: the anchor in this prototype
is in-memory, so the subprocess test reconstructs it from the journal for the
recovery phase. It therefore validates abrupt process death and receiver
commit/replay across the two local SQLite stores, but **does not** validate
independent anchor persistence, coordinated rollback resistance, machine
reboot, power loss, or remote provider semantics.
