# Recovery quorum intersection: fault, recovery, and availability bounds

## Research question

What does a quorum intersection guarantee for an independently retained
recovery witness, and how does the guarantee change when some identities can
equivocate or lose safety-relevant protocol state during recovery?

## Static intersection result

For a fixed membership of size N and quorum size q, any two q-member subsets
intersect in at least:

    max(0, 2q - N)

If up to f identities may be Byzantine and c otherwise-correct identities may
recover after erasing or rolling back their safety-relevant vote/promise state,
a conservative lower bound on the intersection that still retains
non-equivocation state is:

    max(0, 2q - N - f - c)

To guarantee at least one such identity in every pairwise quorum intersection,
choose:

    q >= floor((N + f + c) / 2) + 1

This is only a static signer-set condition. It does not establish that any
member authenticates votes, durably persists promises before acknowledging,
rejects stale epochs, or survives correlated disaster recovery.

## Example matrix

| N | Byzantine budget f | State-erasing recovery budget c | Majority q | Minimum intersection | Minimum state-retaining intersection | q for > f+c intersection |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 0 | 0 | 2 | 1 | 1 | 2 |
| 4 | 1 | 0 | 3 | 2 | 1 | 3 |
| 5 | 1 | 0 | 3 | 1 | 0 | 4 |
| 7 | 2 | 0 | 4 | 1 | 0 | 5 |
| 7 | 2 | 1 | 5 | 3 | 0 | 6 |
| 7 | 2 | 1 | 6 | 5 | 2 | 6 |
| 10 | 3 | 0 | 6 | 2 | 0 | 7 |

The 5-node example is the basic caution: a strict majority of three is enough
for crash-fault intersection, but one Byzantine identity can occupy the
entire guaranteed overlap. Raising q to four restores a state-retaining
intersection under f=1, at the cost of reducing crash tolerance from two
unavailable nodes to one.

The 7-node, f=2 example exposes the recovery-specific risk. With q=5, two
quorums intersect in at least three identities, but those three could consist
of the two Byzantine identities and one correct identity that erased its
prior vote state. A q=6 threshold leaves at least two intersection identities
outside both budgets, but tolerates only one unavailable node.

## Why recovery belongs in the fault budget

A 2026 research paper studies a correct replica that loses its protocol vote
record but retains its identity and signing key. After recovery, it can issue a
conflicting vote under the same identity. The paper derives that conflicting
single-step certificates require the intersection to be explainable by
Byzantine identities plus correct identities that underwent state-erasing
recovery. It also shows that writing a vote durably before releasing its
signature, with recovery unable to roll back that write, prevents this reuse
in its model.

This is a stronger and more precise warning than treating recovery as an
ordinary crash: the node may be available and still vote, but its prior
non-equivocation state is gone. Therefore c must be an explicit budget unless
the recovery mechanism proves that safety-relevant state is restored before
the node resumes signing or acknowledging.

Reference: Arnab Mallick and Indraveni Chebolu, “When Can Stateless Recovery
Defeat Byzantine Quorum Safety? A Tight Normal Form for Single-Step BFT,”
arXiv:2610.07759 (2026),
https://arxiv.org/abs/2610.07759.

## Liveness is a separate calculation

A round can form a *nominal* quorum only when at least q members are
available. The maximum number of unavailable members tolerated by that fixed
threshold is N-q. This raw count does not account for Byzantine members that
withhold votes.

The prototype now reports a second, conservative availability bound:
```

worst_case_state_retaining_available = max(0, N - unavailable - f - c)

```

This assumes the explicitly unavailable identities, Byzantine identities, and
state-erased recovery identities are disjoint. It is deliberately conservative:
Byzantine members may withhold votes, and a state-erased member cannot count as
a trusted non-equivocating voter until its safety state is restored. The new
`can_form_state_retaining_quorum` and
`state_retaining_liveness_margin` fields therefore answer a stricter
question than nominal quorum availability.

For N=7, f=2, c=1, q=6, the pairwise intersection contains at least five
identities and at least two remain outside both safety-fault budgets. Yet only
four state-retaining voters are guaranteed if the two Byzantine members
withhold and the recovered member is not trusted to vote. Thus q=6's nominal
crash tolerance of N-q=1 is not a simultaneous liveness guarantee under the
same f/c assumptions. The model keeps intersection safety, nominal
availability, and worst-case state-retaining availability separate rather
than collapsing them into one PASS/FAIL flag.

A membership reconfiguration is especially sensitive: quorum sizes from two
different configurations must not be compared as if they belonged to one
fixed N. A safe reconfiguration protocol needs an explicit joint-consensus or
equivalent transition rule; this calculator does not model reconfiguration.

## Prototype and tests

- `research_prototypes/quorum_intersection.py` implements strict input
  validation, majority thresholds, pairwise intersection bounds, Byzantine
  and state-erasing recovery budgets, and both nominal and worst-case state-retaining availability.
- `tests/test_quorum_intersection.py` covers 3/4/5/7/10-member examples,
  recovery-state loss, Byzantine-withholding liveness, crash-availability versus
  intersection separation, and malformed values including bool-as-int rejection.
- The model is deterministic and standard-library-only; tests use pytest.

## What this does not prove

This is not Raft, Paxos, Viewstamped Replication, PBFT, or a production quorum
implementation. It does not simulate message delay, partitions, leader
election, durable write ordering, torn writes, vote signatures, key rotation,
membership changes, or correlated backup restoration. In particular, quorum
intersection is useless if the intersecting identity can have its durable
promise rolled back or if callers can forge an acknowledgement.

A production recovery authority still needs:

1. authenticated, authority-scoped acknowledgements bound to configuration,
   epoch, operation ID, predecessor, target digest, and receipt;
2. durable monotonic promises/fencing state written before acknowledgement,
   with crash-safe commit semantics and recovery that cannot erase it;
3. a linearizable quorum read/CAS boundary and idempotent operation receipts;
4. a membership-change protocol that preserves overlap across configurations;
5. explicit limits for Byzantine identities and state-erasing recoveries;
6. failure-injection tests on the actual storage and deployment topology.

## Acceptance boundary

The prototype is research evidence about static set geometry only. It must not
be used to select production quorum parameters without an explicit fault and
recovery model, measured availability requirements, authenticated member
identities, and a durable consensus design. No runtime, schema, API,
authorization, workflow, or deployment behavior is changed by this research.


## Crash-consistency prototype: write, acknowledge, recover

The follow-up prototype `research_prototypes/durable_vote_ledger.py` models the
critical ordering rule: a signer may acknowledge a vote only after the exact
(configuration, epoch, slot, digest) record has been persisted. Repeating the
same vote is idempotent; a different digest for the same slot is rejected.
The per-configuration high-water epoch rejects stale fencing epochs after
recovery.

The model separates five failure boundaries:

1. **Crash before persistence:** no receipt exists and no acknowledgement may
   be issued. A recovered replica may retry because it has made no promise.
2. **Crash after persistence, before acknowledgement:** recovery retains the
   vote; retrying the same digest is idempotent and a conflicting digest is
   rejected. This may sacrifice liveness, but not non-equivocation.
3. **Crash after acknowledgement:** the persisted vote must survive every
   supported recovery path. Restoring an older snapshot violates the model.
4. **Rollback of an acknowledged vote:** recovery rejects a snapshot whose
   generation is below a separately trusted monotonic generation anchor.
5. **Stale fencing epoch:** after recovery, an epoch below the durable
   high-water mark is rejected even if a caller presents a new proposal slot.

The generation anchor is an explicit trust assumption, not a magic local
counter. It must be stored in a failure domain that cannot be rolled back
together with the vote snapshot (for example, a separately protected
monotonic service or hardware-backed counter with an appropriate threat
model). If an attacker or disaster recovery procedure can roll back both the
snapshot and its anchor, this model cannot detect the rollback. Likewise,
the prototype does not model torn sectors, fsync ordering, replication lag,
quorum reads, signatures, or Byzantine storage; those require storage-level
failure injection and a real consensus design.

Regression cases live in `tests/test_durable_vote_ledger.py`. They cover
write-before-ack, pre-write and post-write crash boundaries, acknowledged
snapshot rollback, stale fencing epochs, configuration scoping, and malformed
inputs. Recovery regressions also reject duplicate vote/fencing keys, mismatched
high-water epochs, invalid generation counters, and inconsistent vote counts. These are model tests only; repository pytest/Ruff and Actions status
must be checked separately on the exact final commit.

Recovery now validates the snapshot as untrusted input before rebuilding the
ledger: generation type/range, vote record shape and fields, duplicate vote
keys, fencing record shape and uniqueness, exact correspondence between
per-configuration high-water epochs and persisted votes, and the lower bound
of generation versus vote count. This closes malformed-snapshot cases in the
in-memory model; it does not authenticate the snapshot or make its generation
anchor durable. Those remain external trust and storage obligations.



## Follow-up: bind recovery to the exact checkpoint contents

A monotonic generation number alone detects restoration of an older snapshot
only when the restored snapshot also carries its original lower generation.
It does **not** detect same-generation substitution, selective deletion, or a
backup tool that restores old vote rows while preserving or rewriting the
generation field. For example, a snapshot containing one acknowledged vote
can be replaced by a different vote at the same generation; a generation-only
comparison still accepts it if the generation matches the anchor.

The prototype now offers an exact-state checkpoint:

- `DurableVoteLedger.trusted_checkpoint()` returns the current generation and
  a SHA-256 digest over a canonical serialization of generation, vote records,
  and per-configuration fencing epochs.
- `recover(..., trusted_checkpoint=...)` requires the restored generation to
  match exactly, validates that generation equals the number of unique vote
  records in this append-only model, and compares the canonical state digest.
- Regressions cover same-generation vote substitution, same-generation vote
  deletion, and impossible generation/count combinations.
- The prior `trusted_generation=...` path remains available as an explicitly
  weaker compatibility mode: it detects only snapshots older than the
  generation floor and cannot detect same-generation content changes.

The checkpoint is still **not a signature or an authenticated anchor**. Its
generation and digest must be retained by an independent trusted authority
outside the snapshot's rollback and write domain. If an attacker can rewrite
both the snapshot and that external checkpoint, the comparison provides no
protection. SHA-256 here is a content commitment, not proof of who produced
the checkpoint. A production design must authenticate and serialize updates
to the external anchor and define crash behavior between committing the vote
and advancing the anchor; this in-memory prototype does not solve that
cross-system atomicity problem.

The exact-generation-equals-vote-count invariant depends on this prototype's
append-only vote model, where each new unique vote increments generation once
and no compaction/deletion operation exists. A production ledger with pruning
or compaction needs a separately defined sequence/commit index and a
checkpoint root over the retained state, not this count invariant.


## Follow-up: serialize the vote/checkpoint crash window

The exact-state digest closes same-generation substitution only if the external
anchor and vote snapshot agree on one committed state. A naive two-write
sequence still has an unsafe recovery ambiguity:

- **Ledger first:** a crash after the vote write but before anchor advancement
  leaves a newer ledger and an older anchor. Blindly trusting either side can
  lose a vote or accept an uncommitted state.
- **Anchor first:** advancing the anchor before the vote is durable can leave
  the trusted checkpoint ahead of the ledger. Recovery then rejects the ledger
  but may have no durable vote payload with which to repair it.

The research prototype adds a small prepare/apply/finalize state machine in
`research_prototypes/checkpoint_transaction.py`:

1. **PREPARED:** the external anchor durably records an operation ID, the
   committed base snapshot, and the exact target snapshot. No vote
   acknowledgement is permitted.
2. **APPLY:** the ledger is advanced to the target. Applying the same prepared
   target again is idempotent. A ledger matching neither the recorded base nor
   target fails closed.
3. **COMMITTED:** only after verifying the exact target ledger does the
   external anchor advance its committed generation+digest and clear the
   pending intent.
4. **ACKNOWLEDGE:** only a receipt matching the committed external anchor may
   be acknowledged.

Recovery from either modeled crash window replays the same pending intent:
if the ledger is still at base, apply target; if already at target, do not
apply twice; then finalize the anchor. This avoids choosing an arbitrary
winner between two disagreeing stores.

`tests/test_checkpoint_transaction.py` covers crash after PREPARED but before
ledger write, crash after ledger write but before COMMITTED, divergent ledger
state, duplicate prepare attempts, premature finalization, and acknowledgement
before/after external commit.

This is a protocol sketch with a deliberately strong assumption: the external
anchor's PREPARED intent is itself durable, authenticated, linearizable, and
available for recovery, and the ledger target write is atomic or independently
detectable as complete. Storing a full target snapshot in the anchor is a
clarity choice for this model, not a scalable production design; a real system
would persist an authenticated operation record/payload or immutable content
address and ensure it remains retrievable. If the anchor and ledger cannot
provide these guarantees, a transactional outbox, replicated log, or consensus
protocol is required. The model does not make two arbitrary storage systems
atomic, and it does not claim protection against an attacker able to rewrite
both domains.

The key safety boundary is unchanged: no signature/acknowledgement escapes
before the anchor records COMMITTED. This may reduce liveness during recovery,
but avoids signing from an ambiguous or partially committed state.


A final acknowledgement-loss window also matters: the anchor may commit
successfully and the process may crash before the caller receives the receipt.
The model retains committed operation receipts across subsequent PREPARE and
COMMIT transitions, so a delayed retry can retrieve the original receipt
without applying a second vote. The regression
`test_lost_ack_after_commit_can_be_recovered_idempotently` covers the initial
case; delayed historical receipt lookup is covered by
`test_old_committed_operation_remains_resolvable_after_newer_commit`. A
production implementation must retain operation-result records for at least
the full retry/replay horizon, not merely the most recent operation.


## Follow-up: concurrent writers and partial ledger writes

The protocol model now includes a monotonically increasing anchor revision.
Prepare and finalize transitions require the caller's expected revision, modeling
a linearizable compare-and-swap (CAS) at the external anchor. A writer that
prepared from an old revision cannot overwrite a later committed state. Only
one pending operation is admitted at a time. This is a serialization point,
not a lock-free throughput design; a real implementation must use the anchor
store's conditional-write/CAS primitive and treat a timeout as an unknown
outcome to be resolved by reading the operation ID and revision.

The model also treats a partial ledger write as neither the recorded base nor
the exact target and fails closed. This is intentionally conservative. The
protocol does not repair torn or partially durable physical writes: a
production ledger must provide atomic record commit, a checksummed WAL with
replay, or an equivalent durable-write protocol, and recovery must distinguish
an incomplete tail from committed state before finalizing the anchor.

Tests added for a stale concurrent writer attempting a CAS with an old anchor
revision and for a partial snapshot that matches neither prepared endpoint.
These are state-machine tests, not real parallel-thread or storage fault
injection. They establish the expected transition rule, not the correctness of
a particular external datastore's linearizability or fsync semantics.


## Follow-up: resolve ambiguous anchor outcomes

A caller timeout is not evidence that a conditional write failed. In
particular, PREPARE or COMMIT may have reached durable storage even when the
response was lost. The caller must read the anchor and resolve the same
operation ID before attempting any new mutation or releasing an acknowledgement.

The checkpoint model now retains committed operation receipts (rather than
only the latest operation ID) and exposes `resolve_operation()`:

- `prepared`: the exact operation is durably pending; resume its recorded
  target through recovery, not a fresh PREPARE.
- a committed receipt: return the original receipt idempotently, even after
  later operations have committed.
- `not_found`: a successful, authoritative read found no pending or committed
  record for that ID. This is distinct from a read failure.
- `AnchorUnavailableError`: the anchor could not be read; the outcome remains
  unknown. Do not acknowledge, create a replacement operation, or infer that
  the write failed. Retry the read when the anchor is available.

Operation IDs are single-use within the retained receipt history. Reusing a
committed ID is rejected. Production retention must cover the full retry and
replay horizon (or use a durable deduplication index with equivalent
retention); pruning receipts earlier would reintroduce ambiguous replay.

Tests cover lost PREPARE response, lost COMMIT response, delayed retry after a
newer commit, unavailable anchor reads, and operation-ID reuse. These remain
state-machine tests: they do not prove network timeout behavior or a real
anchor's read-after-write consistency. The production contract must specify
linearizable operation lookup and conditional writes; if lookup is unavailable,
the safe behavior is to wait/fail closed rather than guess.


Committed receipts remain valid after later operations advance the anchor. The
model acknowledgement check therefore validates membership in the durable
receipt history, not equality with only the current checkpoint. This is
necessary for a delayed caller to complete a lost-response retry safely after
subsequent operations have committed.


## Follow-up: network partition around anchor transitions

A network partition can hide a successful conditional write from its caller.
The caller must treat a lost PREPARE or COMMIT response as an unknown outcome,
not as a failed write. While the anchor cannot be read, the caller must not
issue a replacement operation, acknowledge a vote, or assume the old revision
is still current. Once connectivity returns, it performs an authoritative
operation-ID lookup: a pending intent is resumed, a committed receipt is
returned unchanged, and a truly absent record is reported only after a
successful authoritative read.

The state-machine tests now exercise both partition windows: PREPARE became
durable but its response/read path is unavailable, and COMMIT became durable
but the response was lost. They verify that the outcome stays unknown during
unavailability and is resolved by the same operation ID after the anchor is
readable again. They also verify that a committed operation ID cannot be
replayed as a new operation. A correctness proof still depends on the real
anchor offering linearizable CAS and authoritative operation lookup after
reconnection; stale or eventually consistent reads are insufficient to prove
`not_found`. This model does not emulate packet loss, leases, quorum loss, or
split-brain anchor replicas, and it does not claim a production network
partition implementation.


## Follow-up: bind pending intent to the committed anchor

Adversarial review found that the state machine trusted the contents of a
pending intent without rechecking that its recorded base snapshot still
matched the anchor's committed checkpoint. A corrupted or stale anchor could
therefore retain a plausible pending intent while its committed checkpoint
had moved elsewhere; the ledger transition might then be applied and
finalized against a detached history.

Both the apply and finalize transitions now recompute the checkpoint for the
intent's base snapshot and require exact equality with the anchor's committed
checkpoint. A mismatch fails closed before accepting the ledger target or
advancing the anchor. The regression mutates only the anchor's committed
checkpoint while retaining the pending intent and verifies that both
transitions reject it.

This is a state-machine corruption check, not proof that a production anchor
cannot be modified or rolled back. The committed checkpoint and pending intent
must still be stored atomically under the anchor's authenticated, linearizable
CAS contract.


## Follow-up: validate checkpoint snapshots at the trust boundary

Adversarial review found that the prepared-checkpoint API checked only the
base/target generation relationship before persisting an intent. A caller
could therefore prepare a structurally malformed target snapshot, apply it,
and finalize a commitment to state that the durable vote-ledger recovery
validator would later reject. The prototype now validates both base and target
snapshots against the vote-ledger invariants before PREPARE is accepted.
Finalization also rejects boolean or otherwise malformed anchor revisions
rather than relying on Python equality behavior (where True compares equal to
1).

Regressions cover malformed base and target snapshots, boolean anchor
revisions, and boolean expected revisions. This closes an in-memory model
validation gap; it does not authenticate the anchor or prove physical storage
durability.

## Follow-up: cross-configuration quorum intersection during reconfiguration

A static quorum bound is not inherited automatically when membership changes. Let the old configuration be A and the new configuration be B, with sizes n_A and n_B and overlap m = |A ∩ B|. Their union has size U = n_A + n_B - m. For an old certificate containing q_A distinct signers and a new certificate containing q_B distinct signers, the sharp set-theoretic lower bound is

    |Q_A ∩ Q_B| >= max(0, q_A + q_B - U)

This follows because both signer sets are subsets of A ∪ B; it is attainable by choosing as many distinct union members as possible before reusing an identity. If at most F identities across the union may be Byzantine or may have lost safety-relevant durable state, a sufficient—and under this unconstrained identity-budget abstraction necessary—condition for at least one state-retaining cross-configuration witness is

    q_A + q_B > (n_A + n_B - m) + F

For majority certificates, substitute q_A = floor(n_A/2)+1 and q_B = floor(n_B/2)+1. This exposes why independent majority quorums in adjacent configurations are not by themselves a reconfiguration proof: low membership overlap can make the guaranteed cross-configuration intersection zero. Example: two 7-member configurations with overlap 5 have union size 9; 5-signature certificates in each intersect in at least 1 identity, but a single Byzantine/state-erased identity can consume that entire guaranteed intersection. Increasing overlap to 6 reduces the union to 8, so the guaranteed intersection is 2 and one such faulty identity still leaves one state-retaining witness.

The inequality is about a pair of certificates drawn from different configurations. It is not a complete joint-consensus protocol. A protocol must define which old/new certificates authorize each transition, bind signatures to configuration IDs and epochs, prevent a signer from treating a partially committed transition as active, and preserve durable non-equivocation state across restart. A practical joint-consensus design commonly requires a decision quorum to satisfy both old- and new-configuration thresholds; that is a different quorum family and needs its own pairwise-intersection analysis. This note does not claim that the cross-certificate inequality alone proves Raft joint consensus, Paxos reconfiguration, liveness, or safe membership change.

Availability must be checked separately for each required certificate: the old and new quorum thresholds must each be formable from their respective currently available, state-retaining members. A transition can satisfy the cross-intersection safety inequality and still be unavailable. Conversely, both configurations may individually have available majorities while the cross-configuration safety inequality fails.

A minimal exhaustive oracle for future code should enumerate all subsets Q_A ⊆ A and Q_B ⊆ B at the requested sizes, calculate the minimum intersection, and compare it to max(0, q_A + q_B - |A ∪ B|). It should also enumerate fault placements up to F and verify the residual honest intersection. Boundary cases must include disjoint memberships, identical memberships, nested memberships, unequal quorum sizes, and equality q_A + q_B = U + F (which is unsafe because the required residual intersection is strictly positive). No production membership-transition behavior is implemented by this research-only derivation.

## Follow-up: a conservative intersection bound for joint quorums

Consider a joint configuration with old membership A and new membership B, where |A| = n_A, |B| = n_B, and |A ∩ B| = m. A joint quorum S is any signer set satisfying both |S ∩ A| >= q_A and |S ∩ B| >= q_B. Let U = |A ∪ B| = n_A + n_B - m.

Every joint quorum has at least

    k = max(q_A, q_B, q_A + q_B - m)

members: it must meet each individual threshold, and at most m members can count toward both thresholds. For any two joint quorums S and T, the following is therefore a sound lower bound on their intersection:

    |S ∩ T| >= L
    L = max(0, 2*q_A - n_A, 2*q_B - n_B, 2*k - U)

The first two non-zero terms follow by applying the ordinary intersection bound independently inside A and B. The final term follows because |S| and |T| are each at least k while both are subsets of A ∪ B. Thus, under a global budget F of identities that may be Byzantine or may have lost safety-relevant durable state, **L > F is a sufficient condition** for every pair of joint quorums to share at least one state-retaining identity. This is a conservative sufficient bound; this note does not claim it is always the exact minimum for arbitrary membership shapes.

Example: with n_A = n_B = 7, overlap m = 5, and joint thresholds q_A = q_B = 5, we get U = 9, k = 5, and L = max(0, 3, 3, 1) = 3. Under F = 2, at least one shared identity remains outside the fault/state-erasure budget. This is a stronger statement about two joint quorums (each satisfying both configurations) than the previous section's bound for one old-only certificate paired with one new-only certificate. Do not conflate these two certificate families.

Bounded enumeration checked the proposed L against the exact minimum pairwise intersection over all joint-quorum subsets for all category sizes (old-only, overlap, new-only) with total universe size at most 8 and all valid positive q_A/q_B thresholds: 1,405 parameter cases, all equal, zero counterexamples. This supports the bound in the checked finite range but is not a general proof of tightness; safety relies only on the proved lower-bound direction. A production proof must additionally define joint-configuration activation, epoch/configuration binding, signer persistence, and transition completion rules. Liveness remains a separate per-configuration availability question.


## Follow-up: reconfiguration activation, epoch fencing, and crash recovery

The set-intersection bounds above are necessary inputs to a reconfiguration argument, but they do not define when a configuration becomes authoritative. The following is an abstract safety contract for a **dual-majority joint-consensus profile**. It is a review checklist, not a claim that every consensus protocol uses these exact transitions.

Let each stable configuration have a monotonically increasing epoch e and a canonical configuration digest C_e. A transition to C_(e+1) has a unique transition identifier t. The abstract states are:

- `STABLE(e, C_e)`: only the old stable configuration's decision rule is active.
- `JOINT(e, e+1, C_e, C_(e+1), t)`: decisions require the protocol's joint quorum rule, here assumed to satisfy both old and new thresholds.
- `STABLE(e+1, C_(e+1))`: only the new stable configuration's decision rule is active.

The permitted path is:

1. **Propose:** record a transition intent naming both configuration digests, both epochs, and t. An uncommitted intent does not change the active decision rule.
2. **Enter joint:** commit the joint-configuration record under the protocol's joint decision rule. Only this durable decision changes the active state from STABLE(e) to JOINT(e,e+1).
3. **Finalize:** commit the new-stable record under the joint decision rule. Only this durable decision changes JOINT(e,e+1) to STABLE(e+1).
4. **Serve:** a node may vote or acknowledge a decision only after recovering the authoritative committed state and determining the active quorum family for that log position/decision index.

The two commit points—not message delivery, local proposal, timeout, leader belief, or receipt of a certificate from an arbitrary peer—define the state transitions. A protocol with a different reconfiguration proof may use different authorization rules, but it must supply an equivalent argument for every transition and every crash boundary.

### Required invariants

- **Monotonic fencing:** a node never accepts a decision under an epoch lower than its durable highest committed epoch. Epochs are not reused, including after an abort or a restored backup.
- **Configuration binding:** every vote and certificate is domain-separated and binds the protocol identifier, configuration digest(s), epoch(s), transition ID where applicable, log index/slot, term/ballot, and value digest. A signature for one configuration or phase cannot be replayed as authorization for another.
- **Single active rule:** for each committed log position/decision index, recovery yields one authoritative configuration state. A node cannot infer JOINT or STABLE(e+1) merely from a locally persisted proposal.
- **Joint-only middle phase:** after the joint record commits and before finalization commits, old-only and new-only quorum certificates are insufficient in this dual-majority profile.
- **Recover before vote:** after restart, a signer must restore and validate its committed configuration state, highest epoch, and non-equivocation ledger before signing anything. If those records cannot be authenticated or their freshness cannot be established, it remains unavailable for voting.
- **No implicit rollback:** once JOINT is committed, deleting the pending transition or reverting local state to STABLE(e) is not an abort protocol. An abort must itself be an explicit, uniquely identified decision authorized by the currently active joint rule; it must preserve monotonic epoch fencing.

### Crash and partition matrix

| Failure boundary | Authoritative recovery state | Safe action |
| --- | --- | --- |
| Intent proposed, joint record not committed | STABLE(e), if the durable log confirms no joint decision | Continue under old rule; discard or retry the uncommitted intent by its ID. |
| Joint record committed, response lost | JOINT(e,e+1) | Resolve the decision from the authoritative log/anchor; do not resume old-only voting. |
| Joint committed, finalization absent | JOINT(e,e+1) | Continue with joint quorums, or commit an explicit joint-authorized abort. Do not activate new-only voting. |
| Finalization committed, response lost | STABLE(e+1) | Recover the committed new configuration and fence all old-epoch leaders/signers. |
| Restart sees a stale snapshot or conflicting transition record | Unknown / invalid | Fail closed; do not vote until an authoritative recovery path resolves it. |
| Anchor/log unavailable during an ambiguous commit outcome | Unknown | Do not guess whether the transition committed; wait or remain unavailable. |

A stale leader that resumes after finalization must be rejected by durable epoch fencing even if it still holds an old lease, cached membership, or a previously valid old-epoch certificate. Lease expiration alone is not a substitute for configuration fencing unless the protocol proves the timing and clock assumptions needed for that claim.

### Durable signer state and recovery obligations

The signer’s durable record should include at least the active configuration digest and epoch, any committed transition identifier and phase, the highest accepted term/ballot or equivalent, and the vote/promise history needed to reject conflicting signatures. A recovery checkpoint must bind these fields together; independently restoring the configuration pointer and vote ledger can create a mixed state that never existed.

The checkpoint/anchor model earlier in this document illustrates one possible ordering contract: persist an authenticated, monotonic PREPARED intent before mutating the ledger; apply only the exact prepared target; commit a receipt that binds the resulting snapshot; and resolve retries by operation ID using an authoritative lookup. A production consensus implementation must prove that its actual log, metadata store, and signer ledger provide equivalent atomicity and freshness. If both the snapshot and its purported freshness anchor can roll back together, the signer cannot detect that rollback from those two artifacts alone.

Key rotation and identity replacement need explicit semantics too. Membership overlap must be counted by stable protocol identities, not by raw public-key byte equality or reusable node labels. If a replacement key represents the same logical member, the protocol must define whether it inherits that member's durable vote history; if it is a new identity, it must not silently inherit quorum weight or erase prior fault accounting.

### What this model does not prove

This abstract state machine does not establish the correctness of Raft, Paxos, a particular replicated log, leader leases, network timing, key management, or storage durability. It does not prove that a proposed transition is live or that the joint quorum is available. Those require protocol-specific proofs and operational availability checks. The model's purpose is to make the activation linearization points, stale-epoch rejection rules, and restart obligations explicit so they can be turned into implementation-specific tests.

Suggested future adversarial tests should crash immediately before and after each durable transition; lose the response after a successful joint/finalize commit; restart a stale leader with old cached configuration; restore a signer snapshot with an older epoch or mismatched vote ledger; replay certificates across epochs/configuration digests; and partition the authority during operation lookup. Each test should assert not only that the invalid vote is rejected, but also that no acknowledgement or externally visible activation is emitted before the authoritative commit is established.


### Executable reconfiguration state-machine probe

Added `research_prototypes/reconfiguration_state.py` and
`tests/test_reconfiguration_state.py` as a small deterministic model of the
dual-majority profile above. The model requires both membership thresholds for
joint-entry, finalization, and abort certificates; binds each certificate to
both configuration IDs/epochs, the transition ID, and the action; and accepts
joint-phase votes only under a transition-specific joint identifier. A
proposal alone leaves the old stable rule active.

The probe makes the epoch consequence of abort explicit: after a joint
abort, the old membership resumes under the **consumed new epoch**, so old
epoch leaders remain fenced and that epoch cannot be reused. Recovery requires
the supplied snapshot to match an exact external trusted snapshot, modeling
the need for an anchor outside the snapshot's rollback domain. A local
snapshot by itself cannot prove that it is the newest committed state.

Tests cover pre-commit proposal behavior, missing old/new threshold,
certificate replay across action/configuration, joint-only vote binding,
finalization authorization, explicit abort and epoch consumption, restart
preservation, and rollback against a mismatching trusted anchor. The probe
uses abstract signer identities and in-memory state; it does not implement
cryptographic signatures, a replicated log, atomic durable storage, or a
production consensus protocol. Repository CI is the execution authority for
these new tests; no local test result is implied by adding them.


### Recovery validation — reject reused joint configuration identity

Adversarial review found that `propose()` rejected a target whose configuration
ID matched the active configuration, but `recover()` did not independently
enforce that invariant for an externally anchored JOINT snapshot. A malformed
snapshot could therefore describe a membership transition while reusing the
old configuration identity. Exact equality with a trusted checkpoint proves
that the snapshot matches the anchor; it does not make an internally
impossible transition valid.

Recovery now rejects a JOINT target whose configuration ID equals the active
configuration ID. A regression supplies the same malformed snapshot as both
the candidate and trusted anchor and requires semantic validation to fail
closed. This keeps checkpoint authenticity/freshness separate from state
machine validity. The model still assumes the external anchor is authentic and
does not prove production serialization, cryptographic binding, or consensus
commit behavior. Repository tests, Ruff, and exact-head CI remain required.
