# Paged checkpoint publication: crash boundaries and trust ordering

## Research question

How should a paged event replay publish a checkpoint without allowing a cursor,
semantic snapshot, or external trust anchor to get ahead of the evidence that
was durably validated?

## Prototype

`research_prototypes/quota_checkpoint_publication.py` is a pure recovery
planner for three durable boundaries:

1. Verify a page against one stable local SQLite read snapshot.
2. Persist the semantic checkpoint and pagination cursor together.
3. Persist an operation-bound prepare intent, then compare-and-swap the
   external trust anchor.

The trusted anchor binds sequence, event-chain digest, semantic-state digest,
and a domain-separated metadata digest of the exact pagination cursor and
source snapshot identifier. The durable prepare intent carries those exact
metadata values and must match the anchor digest on both CAS retry and recovery. A page cursor is part of
the local checkpoint record, not an independent progress marker. The planner refuses to publish if the cursor and
checkpoint were not committed atomically, if the page was not validated, or
if the candidate does not extend the exact trusted anchor prefix.

## Crash matrix

| Crash boundary | Durable local state | External anchor | Recovery |
| --- | --- | --- | --- |
| During page verification | Previous checkpoint/cursor only | Previous anchor | Re-read and verify the page; no cursor advance |
| After page verification, before local transaction | Previous checkpoint/cursor only | Previous anchor | Re-run page verification; verified in-memory work is not durable evidence |
| During checkpoint/cursor transaction | Either both old or both new | Previous anchor | SQLite transaction decides; never accept a split cursor/checkpoint pair |
| After checkpoint persistence, before prepare intent | New validated checkpoint and cursor | Previous anchor | Persist an operation-bound prepare intent after rechecking prefix |
| After prepare intent, before anchor CAS | Checkpoint and intent durable | Previous anchor | Retry CAS with the same operation ID and expected anchor |
| Anchor CAS committed, response lost | Checkpoint and intent durable | Target anchor + receipt | Verify exact target and receipt; complete idempotently |
| Anchor advanced but local checkpoint absent/rolled back | Missing or stale local checkpoint | Target anchor | Fail closed; restore/replay from a trusted source |
| Local database restored from a backup older than the external anchor | Missing or earlier checkpoint, with no pending intent | Advanced trusted anchor | Fail closed; do not restart paging from the restored cursor or republish from the backup |
| Anchor advanced but local semantic digest differs | Conflicting local state | Target anchor | Fail closed; do not rewrite or silently repair the trusted tuple |

## Invariants

- A cursor never advances unless the page's chain and semantic state are
  validated and the resulting checkpoint is committed in the same local
  transaction.
- The local candidate binds its source snapshot identifier, prefix position,
  terminal sequence, chain digest, semantic digest, and cursor.
- The external anchor is not advanced until the candidate and operation intent
  are durable.
- The genesis anchor is canonical: sequence and revision are zero, and chain,
  semantic, and checkpoint-metadata digests are all the all-zero SHA-256 value.
  A noncanonical sequence-zero tuple is malformed, not an alternate trust root.
- The anchor CAS compares the full expected tuple and revision; retries reuse
  the same operation ID and target. The durable intent binds the target cursor
  and source snapshot ID, so recovery rejects cursor/snapshot substitution even
  when sequence and content digests still match.
- A finalized anchor is accepted only with a matching operation receipt and
  exact local checkpoint tuple.
- An anchor ahead of the durable local checkpoint, a forked prefix, missing
  receipt, or semantic digest mismatch fails closed. A missing checkpoint at a
  non-genesis anchor, or a restored checkpoint behind that anchor after intent
  cleanup, is classified as a likely backup rollback rather than a fresh start.
  A checkpoint at the anchor sequence may resume only when chain, semantic,
  cursor, and snapshot metadata all match the trusted anchor.
- A page replay or retry must be idempotent; duplicate delivery cannot advance
  the cursor twice or change the semantic result.

## Adapter obligations and limits

This planner does not verify event pages, authenticate the external anchor,
perform SQLite transactions, or prove that `snapshot_id` is stable. A real
adapter must:

- open one consistent SQLite read snapshot and stream/verify the event chain
  and semantic projection from that snapshot;
- commit checkpoint tuple and cursor in one transaction, with the configured
  SQLite durability mode;
- persist the prepare intent before external publication;
- perform anchor CAS and its idempotency receipt atomically in the anchor's
  own trust domain;
- read the durable anchor receipt from that authority, not from local state;
- test process termination, OS crash, WAL recovery, backup rollback, duplicate
  pages, and authority failover on the supported storage stack.

The boolean evidence fields in the pure model represent adapter assertions;
they are not cryptographic proofs. This remains research-only and does not
change runtime quota admission, persistence, or deployment behavior.


## Recovery classification refinements

- Structural validation checks that a prefix digest is well-formed, but a well-formed digest that disagrees with the trusted anchor is a state conflict. Return the explicit fail-closed prefix-conflict action rather than raising an input-shape exception; recovery tooling must preserve the distinction between malformed input and a validly encoded fork.
- When no publication intent exists, check cursor/checkpoint atomic persistence before page-validation status. If persistence was split, recovery cannot safely assume which progress marker advanced and must fail closed; only an atomically persisted but unvalidated candidate may be discarded and replayed.


## Cursor and snapshot substitution finding

A checkpoint can retain the expected sequence, chain digest, and semantic
state digest while its persisted cursor or source snapshot identifier is
replaced. If recovery compares only the content tuple, it can accept the
checkpoint and publish an anchor while resuming from a cursor that skips or
repeats source events, or from a different read snapshot. The operation-bound prepare intent therefore records the exact target cursor
and snapshot ID, while the externally protected anchor stores a domain-separated
SHA-256 digest over their length-prefixed UTF-8 encodings. Both pre-CAS retry
and post-CAS completion require the candidate metadata to match the intent and
the trusted anchor digest. This prevents a local attacker from replacing both
the candidate cursor and its local intent without also changing the external
trust anchor. The adapter must use the same canonical digest construction.



## External-anchor rollback boundary

The two-store crash probe models the anchor as an independently committed
SQLite file, but independence of files is not the same as rollback resistance.
A negative-control regression snapshots both stores at genesis, advances the
local checkpoint and external anchor, then restores both older snapshots.
The recovery classifier sees a mutually consistent genesis pair and returns
`retry_page_verification`; no local comparison can infer that a later trusted
revision once existed.

Therefore the external authority is a real trust root only if its accepted
revision cannot be rolled back together with the application backup set. An
adapter must obtain monotonicity from outside that set (for example, a
separately administered append-only witness, hardware-backed monotonic
counter, quorum-backed log, or a service whose disaster-recovery process
preserves and verifies the highest committed revision). Merely placing the
anchor in another SQLite file, host directory, volume, or backup job is not
sufficient if operators or an attacker can restore it to an older consistent
snapshot.

Authority disaster recovery must fail closed until the latest accepted
revision and receipt are re-established from an independent witness. This
probe does not implement that witness or prove any candidate mechanism; it
pins the impossibility boundary so deployments do not overstate a
rollbackable external database as anti-rollback protection.


## Independent monotonic-witness prototype

The two-store negative control above establishes an impossibility boundary:
if disaster recovery restores both the application database and the supposed
external authority to mutually consistent older snapshots, their pair cannot
reconstruct the lost later revision. The follow-up prototype
`research_prototypes/quota_rollback_witness.py` models the minimum additional
comparison needed when a third witness is retained outside both backup sets.

The witness binds the accepted sequence, authority revision, chain digest, and
operation receipt ID. Recovery accepts only an exact tuple match. An authority
behind the witness is classified as `fail_closed_anchor_rollback`; an authority
ahead of it is `fail_closed_unwitnessed_advance`; same-revision tuple changes
are `fail_closed_anchor_fork`. The prototype rejects malformed values,
including bool-as-int, a genesis tuple with a nonzero digest/revision or a
non-`genesis` receipt, and reuse of the reserved `genesis` receipt at a
positive sequence.

This is a classification model, not an implementation of a trusted witness.
It does not prove that the witness is authentic, durable, append-only, or
available. Production must specify witness write authorization, atomic
monotonic compare-and-advance, receipt retention, quorum/failover semantics,
backup exclusion, and recovery after witness loss. If the witness can be
restored or rewritten by the same authority as the two databases, the
three-store model merely moves the rollback problem one level outward.


## Crash-consistency of the third-witness publication protocol

The three-store comparison is necessary but not sufficient: publication across
an application SQLite database, an anchor authority, and an independently
retained witness is not one atomic transaction. A correct adapter must define
the ordering and recovery semantics for every durable boundary. In particular,
the witness must not be advanced by merely copying the current anchor value;
it must validate an authority-issued operation receipt and enforce a
compare-and-advance against its own last accepted tuple.

### Durable-state matrix

Let A be the application checkpoint, E the external anchor authority, and W
the independent monotonic witness. n is the previous accepted tuple and n+1
is the candidate tuple.

| Durable state after crash | Interpretation | Recovery rule |
| --- | --- | --- |
| A=n, E=n, W=n | No publication became durable | Retry from n |
| A=n+1, E=n, W=n | Local candidate committed, publication not accepted | Revalidate candidate and retry the same operation ID; do not invent a new receipt |
| A=n+1, E=n+1, W=n | Authority committed, witness not advanced | Verify the authority's durable receipt and exact target; idempotently advance W from n to n+1 |
| A=n, E=n+1, W=n | Authority committed but local checkpoint is absent/stale | Fail closed; restore/replay A from trusted source before declaring completion |
| A=n, E=n+1, W=n+1 | Witness confirms a revision whose local checkpoint is absent/stale | Fail closed; never treat A=n as a fresh genesis or republish it |
| A=n+1, E=n, W=n+1 | Inconsistent authority/witness ordering or rollback | Fail closed and raise an integrity incident |
| A=n+1, E=n+1, W=n+1 | All three durable records agree | Accept only after exact tuple and receipt verification |
| Any same-revision tuple mismatch | Fork, substitution, or corruption | Fail closed; do not auto-repair any store |

The matrix assumes each individual store provides the durability guarantees
claimed by its adapter. It does not assume a distributed transaction across
stores. A restore of W to n after it had accepted n+1 is outside the safe
model: W must detect that rollback from its own independent monotonic
mechanism, or recovery cannot distinguish the restored witness from one that
never advanced.

### Required publication phases

1. **Prepare locally.** Persist the complete candidate checkpoint and a
   stable operation ID in one SQLite transaction. The candidate binds the
   expected predecessor tuple and target tuple. A retry must reuse this
   operation ID and exact target.
2. **Commit at authority.** The anchor authority performs a conditional
   compare-and-advance from the expected predecessor. It atomically retains
   an authenticated receipt binding operation ID, predecessor, target, and
   authority revision. Repeating the same operation ID and target returns
   the same receipt; reusing the ID with a different target is rejected.
3. **Witness the receipt.** The independent witness verifies the authority
   receipt (including authority identity and operation binding), then
   compare-and-advances from its exact previous tuple. It durably records the
   receipt identity and target. A duplicate request is idempotent; a stale
   predecessor, skipped revision, or conflicting reuse is rejected.
4. **Finalize locally.** Mark the local operation complete only after reading
   back the authority tuple/receipt and witness tuple/receipt from their
   respective trust domains and verifying exact agreement. Cleanup of the
   local prepare intent is safe only after this verification and must not
   erase the evidence needed for recovery or audit.

### Important limitation

The ordering above intentionally allows recoverable intermediate states; it
does not make them equivalent to a completed publication. A=n+1 with E/W at
n is a pending candidate, not an accepted checkpoint. E=n+1 with W=n is an
authority commit awaiting witness confirmation, not a trusted final state.
W=n+1 with A or E behind is an integrity failure until the lagging store is
reconciled from authenticated evidence. If the authority cannot provide a
durable, verifiable receipt after a lost response, the protocol must stop
rather than infer success from a local intent.

The witness's own monotonicity is the ultimate assumption. If the same
operator, backup policy, or attacker can restore W together with A and E,
the three-store protocol has the same rollback impossibility as the earlier
two-store model. A production design must document the independent failure
domain, restore procedure, quorum/failover behavior, key rotation, receipt
retention, and a tested response to witness unavailability or loss.


## Witness quorum, fencing, and failover requirements

The witness API must expose a linearizable conditional operation, not a
read-then-write sequence assembled by clients. Otherwise two authority
failovers can both observe predecessor n and independently publish competing
successors. The witness must serialize compare-and-advance at its own trust
boundary and durably bind each accepted transition to one unique operation
receipt.

A production contract should require:

- **Linearizable CAS:** accept only when the stored predecessor tuple exactly
  equals the caller's expected tuple. The witness assigns or verifies a
  strictly increasing witness revision and rejects skipped, stale, or
  conflicting transitions.
- **Receipt authentication:** verify a cryptographic signature or
  authenticated channel identity for the authority receipt. The receipt binds
  authority identity/key epoch, operation ID, expected predecessor, target
  tuple, and authority revision. A caller-supplied receipt string is only an
  identifier, not proof.
- **Idempotency:** the same operation ID and byte-for-byte equivalent signed
  receipt return the original witness result. Reuse with a different target,
  predecessor, authority epoch, or receipt is a conflict.
- **Fencing:** each authority leader/failover epoch has a fencing token
  protected by the witness. Once a newer epoch is accepted, a stale former
  leader cannot advance the witness, even if it can still reach a replica.
- **Quorum durability:** a successful witness response is issued only after
  the record is committed to the configured durable quorum. Acknowledgement
  from one potentially stale replica is insufficient. The documented failure
  model must state what happens under partitions and loss of quorum.
- **Failover continuity:** promotion of a replica requires proof that it has
  the highest committed witness revision, or reconciliation against an
  independent quorum/ledger. If the highest revision cannot be established,
  the service remains unavailable for writes rather than electing a possibly
  stale replica.
- **Key rotation and revocation:** authority key epochs and revocation state
  are themselves monotonic witness metadata. Recovery must not accept an old
  key merely because a backup predates its revocation.
- **Restore and rebuild:** restoring witness storage must verify the highest
  accepted revision against a separately protected recovery record or
  quorum. A restored snapshot alone cannot attest to its own freshness.

### Partition and failover decision table

| Condition | Witness write behavior | Recovery behavior |
| --- | --- | --- |
| Quorum available, expected predecessor current, receipt valid | Commit CAS and return durable receipt | Continue to local finalization |
| Quorum unavailable or partitioned | Reject/timeout; do not acknowledge success | Preserve prepare intent and retry same operation after quorum recovery |
| Two leaders present with different fencing epochs | Accept only the current fenced epoch | Reject stale leader; surface split-brain incident |
| Promoted replica cannot prove highest committed revision | Keep writes unavailable | Reconcile from independent quorum/recovery evidence |
| Duplicate operation and identical receipt | Return original committed result | Complete idempotently |
| Duplicate operation ID with altered receipt/target | Reject as conflict | Fail closed and retain incident evidence |
| Authority signing key revoked or epoch stale | Reject receipt | Require key-state reconciliation; never bypass revocation |

This contract makes availability subordinate to integrity during uncertain
failover. A design that permits writes from a stale replica to preserve
availability can create two accepted histories and defeats the monotonic
witness guarantee. The pure Python prototype remains only a tuple
classification function: it does not simulate quorum consensus, fencing,
signature verification, or crash-durable witness storage.


## Adversarial witness-transition acceptance model

The pure model in `research_prototypes/quota_witness_protocol.py` turns selected
witness API requirements into deterministic state-transition checks. It is
deliberately in-memory and assumes a single serialized witness leader; it is
not a consensus implementation or a production adapter.

The transition model accepts a request only when the supplied expected tuple
matches the current witness tuple, the candidate revision is exactly the next
authority revision, the sequence advances, the receipt identifier binds to the
target, the fencing epoch equals the currently registered epoch, the receipt
is asserted authenticated, and quorum is asserted available. Rejected
transitions leave both the current tuple and operation registry unchanged.

### Adversarial cases pinned by tests

| Attempt | Expected result | State effect |
| --- | --- | --- |
| Valid next transition | `witness_advanced` | Advance once and retain operation fingerprint |
| Exact retry with same operation, target, receipt, and epoch | `witness_already_committed` | No second advance |
| Same operation ID with altered predecessor/target/receipt/epoch | `fail_closed_operation_id_conflict` | No mutation |
| Receipt ID reused by a different operation/revision | `fail_closed_receipt_reuse` | No mutation |
| Retry while quorum is unavailable | `witness_quorum_unavailable` | No acknowledgement or mutation |
| Retry with an unauthenticated receipt assertion | `fail_closed_unauthenticated_receipt` | No acknowledgement or mutation |
| Old fencing epoch | `fail_closed_stale_fencing_epoch` | No mutation |
| Unregistered future fencing epoch | `fail_closed_unregistered_fencing_epoch` | No mutation |
| Stale expected predecessor | `fail_closed_stale_predecessor` | No mutation |
| Receipt ID does not match target | `fail_closed_receipt_target_mismatch` | No mutation |
| Repeated/skipped authority revision or non-advancing sequence | `fail_closed_nonmonotonic_target` | No mutation |

The idempotent acknowledgement path still requires quorum and an authenticated
receipt assertion. This prevents a cached operation identifier from becoming
an unauthenticated success oracle or being acknowledged by an isolated
replica. An exact retry may return the prior result only after those adapter
preconditions hold.

### Model boundaries and production acceptance gaps

- `receipt_authenticated` and `quorum_available` are booleans supplied by
  the caller. They are test seams, not cryptographic verification or evidence
  that a consensus quorum committed the record.
- The model now exports and restores a JSON-compatible snapshot containing
  the witness head, registered fencing epoch, and operation fingerprints.
  This supports deterministic restart simulation and structural validation;
  it is not durable storage, authenticated snapshot provenance, atomic
  persistence, or rollback protection. Replacing it with a valid older
  snapshot remains undetectable without an independent monotonic trust root.
  Production must atomically persist the operation registry and witness head
  in the independently protected quorum trust domain.
- The model includes a fencing-epoch registration transition, but
  `epoch_authorized` is only a caller-supplied test assertion. It does not
  implement leader election, lease expiry, fencing-token issuance, or
  consensus-backed authorization. A real adapter must durably commit a
  verified epoch before permitting writes under it.
- The in-memory ledger uses a per-instance reentrant lock to serialize
  threaded transition, fencing-registration, and snapshot calls. A concurrent
  identical-operation regression requires exactly one commit result and
  idempotent results for all competing retries; snapshot export waits for an
  in-flight transition and captures a consistent local view. This lock is
  process-local: it does not coordinate multiple processes, hosts, replicas,
  or independent ledger instances, and provides no quorum intersection,
  distributed linearizability, durable atomicity, or failover safety. Those
  properties require integration tests against the selected consensus and
  storage implementation.
- The record validator is structural. It does not verify signed receipt
  bytes, authority key epochs, revocation proofs, or canonical serialization.

Before production acceptance, add storage-backed crash/restart tests, a
concurrent-CAS race test, partition and stale-replica failover tests, fencing
registration/revocation tests, and receipt-signature/key-rotation tests.
The model's passing unit tests alone cannot satisfy any of those gates.


### Fencing-epoch registration transition

The model now includes `register_fencing_epoch`: a new leader epoch can be
registered only through a quorum-available, explicitly authorized transition
and only when its integer epoch is strictly greater than the currently
registered epoch. A stale leader's subsequent witness advance is rejected;
the newly registered epoch may advance the witness. The tests also pin
fail-closed behavior for quorum loss, unauthorized registration, repeated or
decreasing epochs, bool-as-int input, and non-boolean adapter assertions.

This remains an abstract gate: `epoch_authorized` is a caller assertion, not
a verified lease, signed election certificate, or consensus proof. A real
adapter must derive authorization from its leader-election/quorum protocol
and durably commit the fencing epoch before allowing writes under it.


### Simulated snapshot/restore boundary

The protocol model's `snapshot_ledger` and `restore_ledger` functions provide
a JSON-compatible restart seam. Restore validates the snapshot schema,
current witness tuple, fencing epoch, and operation registry, including
receipt binding and operation ordering relative to the restored head. Tests
exercise exact operation retry after restart, stale-leader rejection after
restart, malformed/corrupt snapshots, and an operation record ahead of the
snapshot head.

A negative-control test deliberately restores a structurally valid older
snapshot and demonstrates that the model accepts it. This is expected: local
structure checks cannot establish freshness or authenticity. The production
design therefore needs an independently protected monotonic checkpoint (or
equivalent quorum-backed append-only authority) whose rollback domain is
outside the snapshot's control. Snapshot checksums or signatures alone do
not prevent replay of an older correctly signed image; freshness must be
anchored outside that image.


### Complete witness operation-history validation

The restart validator now checks the retained operation registry as one
complete revision chain, not merely as individually well-formed records.
Starting at the canonical genesis tuple, every revision must have exactly one
operation whose expected predecessor equals the prior revision's target, and
the final target must equal the snapshot's current witness tuple. Missing
predecessors, duplicate target revisions, forks, gaps, and a registry that
does not terminate at the current head fail closed.

This invariant assumes the operation registry is retained in full. A future
compaction design must replace the discarded prefix with an independently
authenticated checkpoint and prove the retained suffix begins at that exact
checkpoint; silently pruning operation records is not compatible with this
model's idempotency/history contract. The validator still cannot detect replay
of a complete older, internally consistent snapshot without the independent
monotonic trust root described above.

The regression advances two operations, removes the first operation from the
serialized registry, and verifies restore rejects the now-disconnected second
operation. This is structural model coverage only; it does not implement
durable atomic storage, cryptographic authentication, quorum, or rollback
resistance.


### Explicit trust-boundary negative control: caller-forged receipt assertion

The transition API accepts `receipt_authenticated` and `quorum_available`
as booleans so tests can explore decision branches without a real authority
or consensus service. Those values are not evidence. A caller able to invoke
the model can submit an arbitrary receipt identifier and set
`receipt_authenticated=True`; the model will advance. A focused negative
control now pins this behavior so the prototype cannot be mistaken for a
cryptographic or quorum-enforcing implementation.

A production adapter must not expose caller-controlled booleans as its trust
boundary. It must receive the authority's signed receipt bytes, resolve the
authority identity and key epoch from trusted configuration, verify the
signature and operation binding locally, enforce revocation/rotation state,
and obtain a linearizable quorum-committed CAS before acknowledging success.
Until those mechanisms exist, the prototype remains a protocol decision
model only and must not be used to authorize checkpoint publication.



### Receipt uniqueness invariant

Adversarial review found that the transition model bound each receipt identifier
to its target tuple but did not prevent the same identifier from being reused
for a later operation. That weakens the operation-to-receipt audit trail: two
distinct authority revisions could appear to have one publication receipt.
The transition now rejects receipt reuse across operation IDs, and snapshot
export/restore require receipt identifiers to be unique across the complete
retained history. Regressions cover live transition rejection and structurally
corrupted snapshots. This is a model-level uniqueness invariant; a production
adapter must still verify signed receipt bytes and authority-issued uniqueness
inside the trusted quorum boundary.


### Ledger construction validation

The in-memory ledger constructor now applies the same structural checks as
snapshot export/restore to any supplied operation registry. This prevents
callers from bypassing the complete-history, receipt-uniqueness, and fencing
epoch invariants by directly constructing a ledger from a malformed registry.
Regression tests cover a missing predecessor and a malformed operation key.
This closes a model API consistency gap only; it does not authenticate an
imported registry or prove its storage has not been rolled back.


### Mutable in-memory ledger validation before transitions

The ledger dataclass exposes mutable current state and an operation registry.
Even with constructor validation, a caller could mutate either after
construction and then ask the transition function to advance from corrupted
state. The transition now revalidates the current witness tuple, fencing epoch,
and complete operation history before evaluating a new CAS. Regressions mutate
the retained history and fencing epoch and verify the transition fails before
changing the head or appending an operation. This is defensive validation of
the in-memory research model, not a substitute for encapsulated durable state
or a trusted storage implementation.


### Local concurrent-call serialization

The research ledger now protects transition, fencing-epoch registration, and
snapshot-export operations with one per-instance reentrant lock. The threaded
regression launches identical operations concurrently and requires one
successful advance with all remaining calls classified as exact retries. A
second regression verifies that snapshot export cannot observe a transition
between its head update and operation-registry update.

This closes a thread-interleaving gap in the single-process model only. The
lock is not shared across processes or hosts and is not a distributed
consensus primitive. Production acceptance still requires a durable,
linearizable quorum compare-and-advance and crash/restart fault injection
against the actual storage adapter.

A focused lock-order regression also holds the ledger transition lock while a
new fencing epoch is requested. The registration must wait until the current
critical section exits; after it commits, an operation carrying the previous
epoch is rejected without changing the witness head or operation registry.
This demonstrates ordering between local transition and fencing-registration
calls in one process. It does not prove distributed leader fencing: a real
adapter must atomically couple epoch registration and write authorization in
the same linearizable quorum authority.

Fencing-epoch registration also revalidates the mutable ledger head, epoch type,
and complete retained operation history before changing the epoch. Regressions
corrupt the operation chain or mutate the epoch after construction and require
registration to fail without changing the fencing epoch or witness head. This
keeps the two state-changing entry points aligned in the in-memory model; it
does not establish distributed fencing or storage authenticity.


### Durable transaction and lost-acknowledgment probe

Added `research_prototypes/quota_witness_sqlite_probe.py` and focused
SQLite tests to make two adapter requirements executable:

- A fencing-epoch update and its registration-id receipt are one local
  transaction. If the process dies before commit, neither survives. If commit
  succeeds but the response is lost, an exact retry with the same registration
  ID and epoch returns `epoch_already_registered`; reusing that ID for a
  different epoch fails closed.
- A witness head update and its operation fingerprint are one local
  transaction. After a commit whose acknowledgment is lost, an exact retry
  returns `witness_already_committed`; changing the target under the same
  operation ID fails closed. An injected storage error while inserting the
  operation record leaves both the head and registry unchanged.
- Once a higher epoch is durably registered, a request carrying the old epoch
  cannot advance the head.

The probe intentionally uses two distinct durable transactions for epoch
registration and a later witness operation. It does not claim that the pair is
one indivisible transaction: a crash after epoch commit but before publication
leaves the new epoch active and the witness head unchanged. Recovery must
retry or explicitly abandon the publication under the new epoch; it must
never silently authorize the old leader. If a product requirement needs epoch
change and a particular witness transition to succeed or fail as one unit,
both records must be part of the same storage transaction / linearizable
consensus command.

SQLite here demonstrates only single-database transaction and restart
semantics. It does not provide independent rollback resistance, remote quorum,
leader election, multi-host fencing, authenticated receipts, or proof against
restoring the SQLite file from an older backup. Production acceptance still
requires fault injection against the actual quorum-backed adapter, including
commit-before-ack loss, pre-commit process death, duplicate retries, conflicting
IDs, stale leaders, partitions, and backup/restore rollback.


The SQLite probe also rejects malformed request identifiers, negative/bool
revision or epoch values, and noncanonical lowercase SHA-256 digests before
opening a write transaction. A two-connection race regression opens separate
SQLite connections and submits competing transitions from the same expected
predecessor; the database write lock serializes them so exactly one advances
and the other observes a stale predecessor. This is a single-file SQLite
serialization property under the test's local connection setup, not evidence
of multi-host consensus, quorum intersection, or behavior under network
partitions.


### Latest follow-up — whole-database rollback negative control
- Added a backup/restore regression for the SQLite witness probe. It snapshots the database while fencing epoch 7 is current, commits epoch 8, then restores the earlier complete database image.
- The restored image reports epoch 7 and accepts a new epoch-7 witness transition. This is an intentional negative control: the local database cannot distinguish its restored state from a legitimate earlier state, so a monotonic value stored in the same rollback domain is not a rollback-resistant trust root.
- The result does not weaken the separate external-witness design; it makes the boundary explicit. Protection requires a monotonic authority whose state and recovery controls are outside the application database's backup/restore domain.
- The test uses SQLite's online backup API to capture a consistent image and restores only after closing the target connection. Runtime behavior and production adapters remain unchanged.


### SQLite durability profile for the local probe
- The SQLite probe now explicitly selects rollback-journal (`DELETE`) mode and `synchronous=FULL` during initialization, rather than inheriting connection defaults silently. A focused regression checks both effective PRAGMA values.
- This makes the local transaction experiment's durability assumptions reproducible across newly initialized connections. It is not a claim of physical-media guarantees: filesystem, VFS, controller, power-loss behavior, and backup/restore controls remain outside this model. In particular, FULL synchronous does not prevent an administrator from restoring an older valid database image.
- A production adapter must select and verify its supported journal/synchronous profile on every connection and test the actual storage stack under process termination and host/power failure. This research probe remains single-file SQLite, not an external monotonic authority or distributed consensus implementation.


## SQLite witness CAS must compare the complete predecessor tuple

The SQLite witness probe's conditional advance now accepts both
`expected_revision` and `expected_digest`, and compares them with the stored
revision and digest inside the same `BEGIN IMMEDIATE` transaction before
writing. The operation-id fingerprint also includes the expected digest, so a
retry cannot silently change its claimed predecessor while keeping the same
operation ID and target. A revision-only comparison is insufficient: if the
stored digest is altered or a same-revision fork is introduced, a caller that
knows only the revision could otherwise advance from a predecessor it never
validated. This is still a local single-database CAS; it does not authenticate
the digest or protect the database from rollback.
