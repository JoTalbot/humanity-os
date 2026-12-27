# Quota event-chain integrity and external anchors

## Research question

Can a local append-only event history detect edits, deletion, reordering, or
rollback when the SQLite authority and its event rows share one trust domain?

## Prototype

`research_prototypes/quota_event_chain.py` builds a deterministic SHA-256
hash chain over canonical quota event payloads. Every record commits to the
previous digest, and verification checks contiguous sequence numbers, link
continuity, payload digest, and an independently retained sequence/digest
checkpoint. The implementation uses only the Python standard library.

The detailed `verify_chain_report()` API returns both the terminal chain
position and the external checkpoint position. Its
`unanchored_suffix_count` and `terminal_is_anchored` fields make an important
distinction explicit: a suffix after the latest external checkpoint can be
internally consistent without being independently authenticated. A privileged
writer can replace that suffix and recompute its hashes while preserving the
anchored prefix. The compatibility `verify_chain()` wrapper still returns the
terminal sequence/digest pair; callers must not treat that terminal digest as
independently trusted unless the supplied checkpoint covers the terminal row.

## Findings

- A hash chain detects edits to history at or before an independently retained
  checkpoint, provided verification starts from the trusted genesis and checks
  the checkpoint digest.
- A separately stored anchor also detects rollback below its recorded sequence.
- A chain without an independent anchor is not an integrity boundary: a writer
  able to rewrite the database can regenerate every digest.
- Rows after the latest external checkpoint are only provisional. Recomputing
  the suffix preserves internal chain consistency and passes verification
  against the earlier checkpoint; the report must expose that suffix rather
  than implying that the terminal digest is trusted.
- An anchor is a freshness checkpoint, not a complete distributed commit
  protocol. The anchor must be advanced durably and monotonically; if SQLite
  commits an event but the external anchor update is lost, recovery needs an
  explicit reconciliation policy.
- SHA-256 chaining provides tamper evidence, not confidentiality, authorization,
  availability, or multi-host consensus. An HMAC adds key-based authenticity
  only while its key remains outside the database trust domain; it still does
  not solve freshness or cross-system atomicity by itself.

## External anchor CAS and reconciliation model

`research_prototypes/quota_anchor_protocol.py` adds a deliberately in-memory
model of an external monotonic checkpoint. It exercises compare-and-swap using
the complete expected snapshot (sequence, digest, revision), accepts an exact
retry when a successful response was lost, and rejects a stale competing
writer or any backward/equal-position mutation. The reconciliation helper
classifies local state as rollback, same-sequence fork, fully anchored, or a
provisional suffix. A terminal sequence/digest pair alone cannot prove that a
longer local chain contains the external anchor's prefix. Therefore callers
must supply the digest observed at the anchor sequence before a longer history
can be classified as a provisional suffix; a missing or mismatched proof is an
anchor conflict. Both CAS and reconciliation validate the complete snapshot
shape, including a non-negative exact-integer revision; malformed revisions
are rejected before state mutation or classification.

The model narrows protocol ambiguity but is not a durable or authenticated
anchor service. Snapshot validation treats sequence zero as the unique genesis
position: its digest must be the all-zero genesis digest, and its revision must
be zero. A revision can advance only when the sequence advances, so a
sequence-zero snapshot with a positive revision is impossible. The same genesis
rule applies to an empty local history; fabricated positions are rejected
rather than classified as rollback or a provisional suffix. In particular:

- An exact retry is idempotent only when the operation ID, expected snapshot,
  and target are identical to a retained operation receipt.
- A stale writer cannot overwrite a checkpoint advanced by a competing writer;
  it must reread and reconcile rather than blindly retry with a new digest.
- A local history behind the external sequence is rollback evidence. A local
  history at the same sequence with a different digest is a fork/conflict.
- A local history ahead of the checkpoint is only a provisional suffix when
  the caller proves the exact digest at the anchored sequence. A terminal
  digest cannot establish that prefix; missing or mismatched proof is an
  anchor conflict. The model never silently promotes an unproven suffix.
- CAS protects ordering among callers of the same trusted anchor service. It
  does not authenticate event semantics, authorize a caller, prevent a service
  operator from lying, or make SQLite and the anchor atomically commit together.

The crash-recovery planner also validates the prepared anchor prefix before
returning `await_sqlite_commit`. A durable prepare record is not evidence that
the current SQLite image still contains the expected anchor: a database that
has rolled back below that sequence is classified as rollback, a same-sequence
digest mismatch is a fork/conflict, and an intermediate local suffix must
prove the expected checkpoint digest before recovery waits for the target
transaction. This prevents a stale or forked database from being treated as a
normal pre-commit state merely because a prepare record exists.

A production design still needs authenticated append authorization, durable
anchor storage, an explicit conflict policy, and crash recovery for both
"SQLite committed / anchor not advanced" and "anchor advanced / client lost
the response". Recovery must never infer event authenticity solely from the
fact that a caller can present a self-consistent chain suffix.

## Test matrix

The focused tests cover normal verification, intermediate and terminal
anchors, an attacker-recomputed provisional suffix after an intermediate
anchor, payload edits, deletion, reordering, link substitution, full-chain
rewrite, rollback below a trusted checkpoint, sequence gaps, and malformed
amounts. The CAS model tests exact retry idempotency, competing stale writers,
monotonicity, rollback/fork/equal/ahead reconciliation, malformed anchors,
and impossible genesis revisions.
These are deterministic unit tests, not a process-crash or storage hardware
durability test.

## Benchmark harness

`research_prototypes/benchmark_quota_event_chain.py` measures chain creation
and verification throughput plus traced Python allocations. It accepts explicit
event counts and repeat counts, emits machine-readable JSON, and verifies the
terminal digest after each measurement. Run it from the repository root:

```bash
python research_prototypes/benchmark_quota_event_chain.py --sizes 1000 10000 100000 --repeats 3
```

A connector-side smoke run on CPython 3.13.5 (100, 1,000, and 5,000 events;
two repeats; best elapsed time) measured approximately 26–28k events/s for
both building and verification. Builder peak traced allocations grew from
about 50 KiB at 100 events to 2.6 MiB at 5,000 events because it returns and
retains the full record list. Verification's measured incremental traced
allocations stayed near 2 KiB because the benchmark starts tracing after the
records are built and passes an iterator; this excludes the caller-owned input
list and is not total process RSS. These are smoke measurements, not portable
performance claims or production capacity targets.

The asymmetry is intentional: chain construction materializes output, while
verification can consume an iterable in one pass with constant auxiliary
working memory. A production paginated verifier should preserve that streaming
property and enforce page/record-size limits at its input boundary.

## Decision boundary

Keep this as a research-only companion to the quota authority event-replay
prototype. Do not claim that a local hash chain alone protects a database from
a privileged writer. A production design must choose an independently protected
monotonic anchor service and specify the crash/reconciliation protocol for the
SQLite-commit/external-anchor gap before relying on the chain for admission or
recovery.

## Crash-consistency recovery planner

`research_prototypes/quota_crash_recovery.py` models the recovery decision
for a two-step protocol with a durable, authenticated prepare record held by
the independent anchor service. It is deliberately a pure planner: it performs
no SQLite writes and no network calls. The prepare record binds an operation ID,
the expected anchor snapshot, and the target sequence/digest.

The intended ordering is:

1. Persist an authenticated prepare intent in the independent anchor service.
2. Commit the event and its hash-chain position in one SQLite transaction.
3. Advance the external anchor with CAS from the exact prepared snapshot.
4. Acknowledge the operation; retries use the same operation ID and target.

Recovery decisions exercised by `tests/test_quota_crash_recovery.py`:

| Crash/recovery observation | Planner action |
| --- | --- |
| Prepare durable, SQLite target absent | Wait; do not advance anchor |
| SQLite target durable, anchor still at prepared snapshot | Finalize anchor CAS |
| Anchor CAS succeeded, response lost | Recognize exact committed target idempotently |
| Anchor ahead of local database | Fail closed; investigate restore/rollback |
| Local target digest differs from prepared digest | Fail closed as conflict |
| Unprepared local suffix | Verify as provisional; never auto-promote |
| Anchor changed since prepare | Fail closed for explicit reconciliation |

The planner applies the same genesis-position invariant as the event-chain
and CAS prototypes: sequence zero must carry the all-zero genesis digest and
revision zero for the external anchor, the pending prepare's expected snapshot,
and empty local history. A positive revision at sequence zero is impossible
because revision changes only when an advance moves the sequence forward.
Syntactically valid but unreachable genesis snapshots are rejected before
recovery classification.

This protocol narrows the ambiguity but does not eliminate distributed failure:
the prepare service must durably authenticate intents, enforce one-use operation
IDs, retain monotonic revisions, and define expiry/recovery for abandoned intents.
A process crash after prepare but before SQLite commit leaves an intent to abort
or safely retry; it must not move the anchor. A crash after SQLite commit but
before CAS leaves a recoverable prepared target. A crash after CAS but before
acknowledgement is handled by exact-target idempotency.

A finalized anchor is recognized as the prepared operation only when its sequence,
digest, and revision (exactly the expected revision plus one) all match. A matching
sequence/digest with an unexpected revision is treated as a pending conflict, not
as proof that this operation committed.

The model assumes SQLite's configured durability guarantees actually hold for
the deployment's filesystem and storage stack. It does not prove power-loss
durability, test WAL checkpoint behavior, authenticate event contents, or
protect against a compromised anchor operator. Production adoption still needs
process-kill/power-loss integration tests, storage-specific durability tests,
and a documented restore procedure. It remains research-only.


### Recovery requires proof of the anchored prefix

A terminal local sequence/digest pair does not prove that the local history
contains a particular earlier checkpoint. In particular, when a durable
prepare targets sequence *N* but SQLite has already advanced beyond *N*, the
terminal digest alone cannot establish that row *N* matches the prepared
digest. Finalizing the external CAS from that observation could anchor a
checkpoint that is absent from (or forked from) the local chain.

The recovery planner therefore accepts `local_digest_at_checkpoint`: the
digest at the trusted sequence selected by the recovery state (the current
anchor sequence when no prepare is pending or the anchor CAS has committed;
otherwise the prepared target sequence). The caller must derive this value
from a verified local chain, not from an untrusted terminal-row assertion.
When local history extends beyond that sequence, a missing or mismatched
checkpoint digest fails closed. Only a verified prefix may proceed to
provisional-suffix reconciliation; the suffix itself remains untrusted until
separately verified and anchored.

This is a protocol-model boundary, not proof that a caller actually verified
SQLite rows. A production adapter must bind the checkpoint digest to a
streaming chain verification over the persisted rows in the same recovery
snapshot/transaction used to make the decision.


### Research follow-up — operation-bound anchor idempotency

A retry keyed only by the target sequence/digest is ambiguous: a second logical
operation using the same target could be mistaken for the first caller's
successful request after its response was lost. Likewise, a reused operation
ID with a different target must not be allowed to inherit the first operation's
success.

The CAS prototype now requires a non-empty `operation_id` and stores a receipt
binding that ID to the exact expected snapshot and target. A retry with the same
ID and identical inputs returns the original committed snapshot, even if a
later operation has since advanced the anchor. Reusing the ID with different
inputs fails closed; a different ID cannot claim the same target using a stale
expected snapshot. This makes the modeled retry contract operation-specific
rather than position-only.

The receipt map is in-memory for research only. A production anchor service
must persist the monotonic snapshot and idempotency receipt atomically in its
own trust domain, define receipt retention/expiry, authenticate operation
identities, and reject key reuse after any retention window. Otherwise a
restart or receipt eviction could reintroduce ambiguity. The added tests cover
lost-response retries, operation-ID target mismatch, distinct-operation replay,
and retry after a later anchor advancement.


The in-memory CAS transition and receipt insertion are serialized under one
lock. A two-thread race regression starts competing advances from the same
snapshot and asserts exactly one winner and one stale-writer conflict. This
tests the model's process-local linearization point; it does not establish
cross-process or distributed serialization. A production service must enforce
the same atomic compare/update/receipt contract in its durable transaction.


### Recovery proof boundary — implicit genesis versus anchored prefix

The recovery planner treats the genesis prefix as intrinsically known: an empty
history is valid only at sequence zero with the all-zero digest, so callers do
not need to redundantly pass a checkpoint digest for sequence zero. For every
non-genesis trusted checkpoint, the adapter must still supply the digest
observed at that exact sequence. In particular, rows beyond an already
finalized non-genesis anchor remain fail-closed unless the adapter proves that
the local chain contains the anchor digest; only then may the suffix be
classified as provisional. This distinction keeps the common genesis-to-first-
commit recovery path usable without weakening proof requirements for later
checkpoints.


### Recovery must bind a finalized checkpoint to its operation receipt

A matching anchor sequence, digest, and revision proves that the anchor is at
the expected position, but does not by itself prove which logical operation
advanced it. Two prepared operations can describe the same target position.
If one operation wins the CAS and the other later observes the same snapshot,
position-only recovery would incorrectly acknowledge the losing operation.

The planner therefore accepts anchor_operation_id, obtained from the anchor
service durable idempotency receipt. When the current anchor matches the pending
target, recovery proceeds only if that receipt operation ID matches the pending
prepare operation_id. Missing, malformed, or different receipt identity fails
closed. The receipt must be read from the same trusted anchor authority that
atomically persists checkpoint state and operation receipts; a caller-supplied
local string is not proof by itself.

This closes an identity ambiguity in the pure planner model. It does not
replace authenticated receipt retrieval, atomic persistence, or authorization
in a production anchor service.


### Reconciliation requires proof of the anchored prefix

The first reconciliation model classified every local history longer than the
anchor as a provisional suffix using only its terminal sequence/digest. That
was too permissive: a longer chain can fork before the anchor sequence and
still have an arbitrary terminal digest. The helper now accepts
`local_digest_at_checkpoint`, and only returns `provisional_suffix` when that
value matches the independently trusted anchor digest. Missing or mismatched
proof returns `anchor_conflict` with a zero provisional count. The adapter
must obtain the checkpoint digest by verifying the same persisted chain
snapshot it is reconciling; the pure model cannot attest to the adapter's
honesty or transaction isolation.

### SQLite WAL durability is a separate recovery dimension

The recovery state machine must distinguish an application-process crash from
an operating-system crash or power loss. SQLite's official WAL documentation
states that commits are durable across application crashes with either
synchronous=NORMAL or synchronous=FULL, but a WAL commit under NORMAL may be
rolled back after an OS crash or power loss. FULL adds a WAL sync on each
commit and is the relevant setting when the protocol requires the SQLite
target to survive that failure class before the external anchor is advanced.
This does not make the SQLite transaction and remote CAS atomic: it only
strengthens the local commit's durability boundary.

The implications for the prepare → SQLite commit → anchor CAS protocol are:

- With WAL synchronous=FULL, a successful local commit is intended to survive
  power loss under SQLite's documented VFS/filesystem assumptions. The remote
  anchor still needs its own durable commit and receipt contract.
- With WAL synchronous=NORMAL, an application crash does not by itself lose a
  committed transaction, but a power loss or OS crash can roll it back. If the
  remote CAS has already advanced, recovery must detect anchor-ahead-of-SQLite
  and fail closed; availability then depends on restoring/replaying the missing
  event from an independently retained, authenticated source.
- synchronous=OFF is incompatible with treating a successful SQLite commit as
  a durable prerequisite for advancing an external trust anchor.
- WAL requires participating processes to share memory on the same host and is
  not suitable for a database on a network filesystem. The independent anchor
  should therefore be a genuinely separate trust/durability service, not a
  second process attempting to coordinate through a shared WAL file.

This is a deployment decision, not a setting the research planner can enforce.
Production acceptance must record the actual journal mode, synchronous value,
SQLite/VFS version, filesystem and storage guarantees, and must test both
process termination and host/power-loss recovery. A green unit-test suite does
not establish those storage guarantees.

References:
- SQLite, [Write-Ahead Logging](https://www.sqlite.org/wal.html)
- SQLite, [PRAGMA synchronous](https://www.sqlite.org/pragma.html)
- RFC 9162, [Certificate Transparency Version 2.0](https://www.rfc-editor.org/rfc/rfc9162.html), as a separate design reference for signed tree heads and consistency proofs; this linear SHA-256 prototype is not a CT implementation.


## Semantic integrity is a separate verification layer

A cryptographically valid event chain can still encode an impossible quota
reservation history. Hash verification answers whether the recorded bytes and
links match the trusted checkpoint; it does not answer whether those records
obey the reservation state machine. For example, a chain can be rebuilt with
valid hashes while moving directly from `held` to `released`, changing an
amount halfway through a reservation, or reusing one idempotency key for two
reservation IDs.

`research_prototypes/quota_event_semantics.py` adds an independent,
research-only semantic audit over the six canonical event payload fields. It
requires contiguous sequence numbers, a first observed state of `held`, the
ordered transitions `held → committed → release_pending → released`, and
stable reservation ID, idempotency key, scope, and amount. It also prevents an
idempotency key from being assigned to a second reservation. The audit rejects
no-op transition events because the authority model returns an existing state
without appending an event for an idempotent retry.

The semantic audit is deliberately separate from hash-chain verification:
callers that need both guarantees must first verify the chain and its external
anchor, then run the semantic audit over the same authenticated event payloads.
A passing semantic report is not proof of quota capacity, authorization,
provider correctness, database durability, or external-anchor authenticity.
The audit is a pure in-memory research helper and is not wired into admission,
replay, production APIs, or runtime recovery.

Focused regressions cover the complete lifecycle, illegal transitions,
post-release events, identity mutation, idempotency-key collision, malformed
sequence values, unknown fields, and independent reservations. These tests
establish the model's declared state-machine contract only; they are not a
production acceptance or concurrency/durability claim.
