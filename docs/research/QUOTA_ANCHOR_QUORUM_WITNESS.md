# Quorum witnesses for rollback-resistant checkpoint anchors

## Research question

The external-anchor rollback probe shows that a second local database is not
independent if both stores can be restored from the same older backup set. This
study models a crash-fault witness quorum: what safety and availability trade
offs follow when several independently administered witnesses retain the
highest accepted checkpoint revision?

## Model

`research_prototypes/quota_anchor_quorum.py` models three or more witnesses
with a strict-majority quorum. Each witness holds one monotonic
`(revision, sequence, digest, operation_id)` position and accepts only an
exact compare-and-swap from its current predecessor. A successful publication
returns acknowledgements from a majority. Reads also require a majority of
witnesses to report the same exact state; a minority or split view fails closed.

The model assumes crash faults, non-Byzantine witnesses, durable monotonic
per-witness state, and authenticated witness identities in the real adapter.
The in-memory acknowledgements are not signatures and do not prove identity.

## Fault scenarios

| Scenario | Expected result | Safety property |
| --- | --- | --- |
| Two of three witnesses available | Publish/read may proceed | A strict majority is required |
| One witness accepts, then writer loses response | Exact operation retry reuses its receipt | No second revision is created |
| One witness accepts, but quorum is unavailable | Publication is not committed | Minority state is not treated as trusted |
| A competing operation reaches a different majority | The stale operation cannot overwrite it | Two committed values cannot both obtain a majority |
| Two publishers race from the same predecessor | At most one obtains a majority; a split minority remains unreadable | Concurrent CAS cannot certify two successors |
| Only a minority can be read | Recovery stops | No local guess or fallback to genesis |
| A read sees different states without a majority | Recovery stops | Split view is not silently resolved |

A minority partial write can be superseded by another operation that obtains
a majority on the remaining witnesses. The first operation then cannot later
complete from its stale predecessor; its local prepare must be treated as
conflicting evidence and recovery must fail closed. The caller must not infer
commit from a timeout or a single witness acknowledgement.

The concurrency regression releases two publishers from the same predecessor
at one barrier. Per-witness locks may serialize one publisher ahead of the
other, or the calls may interleave and leave a split minority. The only
accepted outcomes are one majority-backed result or no readable majority;
the model never promotes a minority to a committed anchor. The latter outcome
is an availability loss requiring explicit operator reconciliation, not an
automatic retry with a new operation identity.

The model also exposes an idempotency-key boundary: if an operation ID was
recorded only by an unavailable minority, the other majority can still accept
a different target under that same ID. The minority's receipt is not a
quorum-committed reservation. A production API must either reserve operation
IDs through its own linearizable quorum step or derive IDs from a canonical
request fingerprint; per-replica receipt checks alone do not provide global
operation-ID uniqueness. The test pins this case rather than claiming a
stronger guarantee.

## Safety argument (crash-fault model)

For `N` witnesses, use `Q = floor(N / 2) + 1`. Any two quorums intersect.
Because each witness durably accepts at most one successor for a given
predecessor and never rolls back, two different target states cannot each be
accepted by a quorum from the same expected revision: at least one intersecting
witness would have to accept both, which its compare-and-swap forbids.

This is not a Byzantine consensus proof. It assumes witnesses do not equivocate,
their durable state is not restored to an earlier revision, and their
acknowledgements cannot be forged. If these assumptions fail, majority counting
alone is not a trust boundary.

## Recovery and operations

- Read the highest exact state supported by a majority before accepting local
  checkpoint history.
- Require a matching majority certificate for every accepted anchor advance.
- Retry an ambiguous publication with the same operation ID, expected tuple,
  and target tuple.
- If a local prepare does not match the quorum-backed anchor, stop and require
  trusted replay; do not reset witnesses or initialize a new genesis state.
- If fewer than a majority of witnesses are available, preserve safety by
  refusing publication and recovery. Availability is intentionally sacrificed.
- Witness backup/restore must itself be anti-rollback. Recover a witness only
  from a newer authenticated state or reconcile it with the remaining quorum;
  never restore a stale witness and count it as independent evidence.

## Limits and production acceptance

This is a deterministic in-memory protocol model, not a durable service,
network protocol, consensus implementation, or production recommendation.
It does not implement signatures, key rotation, witness enrollment, transport
authentication, durable receipt storage, Byzantine fault tolerance, membership
changes, reconfiguration, or split-brain fencing across independently restored
witnesses. The simplified model also has no timeouts or background repair.

A real adapter needs:
- independently administered failure and backup domains;
- authenticated witness identities and signed acknowledgements;
- durable per-witness CAS and operation receipts;
- strict-majority write and read quorums over a fixed membership;
- explicit fencing and operator recovery for lost or rolled-back witnesses;
- partition, process-crash, disk-loss, restore, and concurrent-publisher tests;
- measured availability and p50/p95/p99 publication/recovery latency.

Research-only. No runtime quota behavior, production schema, authority client,
deployment, or release behavior is changed.


## Stale-witness recovery and rejoin boundary

A witness that missed a committed revision is not repaired by simply
reappearing in the configured member list. If the other two members hold a
majority-backed revision, that majority remains readable, but a read using
one current member plus the stale witness must fail. A later compare-and-swap
using that stale predecessor must also fail to obtain a majority; it may leave
a newer minority prepare on the current member, which is not a commit.

The prototype intentionally has no in-place witness reset or automatic
catch-up operation. Such a method would need a stronger protocol than copying
the highest sequence observed locally. A production rejoin procedure must:

1. Quarantine the returning witness; do not count it toward read or write
   quorum and do not serve its local state.
2. Read the exact committed tuple from a trusted majority and verify its
   authenticated commit evidence and membership epoch.
3. Transfer a snapshot plus verifiable history/proof from that committed
   point. If compacted history is used, require an independently authenticated
   checkpoint and explicit proof that no committed revision is skipped.
4. Install the state through a fenced, durable catch-up protocol. A stale
   process must not be able to acknowledge writes after installation.
5. Re-admit the witness only after its identity, key epoch, installed
   revision, and membership configuration are committed by the authority.
   If the old witness's monotonic state cannot be trusted, retire its identity
   and enroll a new one; never lower a trusted revision to make it rejoin.

If a majority is unavailable, there is no safe source for automatic repair.
Stop and require operator recovery from an independently retained authority.
A membership change itself needs a consensus/reconfiguration protocol; this
fixed-membership model does not implement one.

The regression named
test_stale_witness_cannot_rejoin_by_counting_it_as_a_current_replica pins the
conservative behavior: the current majority remains readable, a mixed
current/stale pair is not a quorum, and a write through that pair cannot
silently heal or count the stale member. This is a fail-closed availability
trade-off, not a complete re-enrollment implementation.


## Loss of the committed majority

If a committed revision was accepted by two of three witnesses and only the
third, stale witness remains reachable, its older state is not a recovery
authority. A read must fail because no exact state has a majority. A writer
must not initialize a replacement history from that stale genesis or accept a
new successor from the obsolete predecessor. When the original majority
returns, it can still prove the committed tuple.

If the original majority is permanently lost, this fixed-membership model
cannot safely reconstruct the latest committed state from a minority. Recovery
requires an independently retained authenticated commit record or an
operator-approved disaster-recovery procedure that establishes a new trust
epoch without pretending the old history was preserved. Otherwise remain
unavailable. This model deliberately does not implement that exceptional
trust-root replacement procedure.


## Exceptional trust-epoch rollover after permanent quorum loss

This section specifies a recovery contract; it is **not implemented** by
`QuorumAnchor`. The current prototype has a fixed membership, no epoch field,
no signatures, no enrollment API, and no external recovery authority. A
minority witness must never be allowed to turn its local state into a new
authoritative history merely by incrementing a counter.

A rollover is permitted only as an explicit trust-root replacement under an
independent disaster-recovery authority. That authority must be outside the
failed witness quorum's failure and rollback domains and must retain its own
durable, anti-rollback epoch registry. Its authorization record must bind at
least:

- the repository/system identity and the exact prior trust-epoch identifier;
- the reason the prior quorum is declared permanently unavailable;
- the last independently authenticated committed checkpoint, if one is
  available, or an explicit `history-continuity-unknown` marker if it is not;
- the complete new membership/configuration digest, witness identities, and
  key identifiers/epochs;
- the new monotonically increasing trust-epoch number and a unique rollover
  operation identifier;
- the operator/authority approvals and the signed, durable recovery record.

The new epoch must be committed to the independent recovery registry before
any new-epoch witness is admitted or any checkpoint is published. The
registry must reject epoch rollback, duplicate/conflicting rollover IDs, and
a second configuration for the same epoch. Authorization based only on a
remaining minority, a local database value, or an unauthenticated operator
boolean is insufficient.

Epoch separation is a hard verification boundary. Every witness acknowledgement
and quorum certificate must carry and authenticate the epoch identifier and
configuration digest. Verification in epoch E+1 must reject certificates,
receipts, membership proofs, and keys scoped to E, even when their sequence,
revision, and checkpoint digest otherwise look valid. Old witness identities
must be fenced or retired; a returning old-epoch witness is quarantined and
cannot count toward the new quorum until it has been explicitly enrolled under
the new configuration. Key rotation/revocation and process fencing must prevent
a stale process from continuing to sign or acknowledge old-epoch writes.

There are two distinct recovery outcomes:

1. **Continuity-preserving rollover:** an independent authenticated commit
   record establishes the last committed old-epoch tuple. The new epoch's
   genesis/transition record references that tuple and the recovery
   authorization, making the boundary auditable.
2. **Continuity-unknown rollover:** no trustworthy record establishes the
   last committed tuple. The new epoch must begin with an explicit, durable
   history gap and must not claim to extend, supersede, or have recovered the
   old history. Consumers requiring continuous history remain blocked until
   an independently trusted reconciliation supplies the missing evidence.

Minimum acceptance tests for a future implementation:

- a minority cannot authorize or commit a rollover;
- the recovery registry rejects a lower epoch, same-epoch conflicting
  configuration, duplicate ID with different contents, and replayed
  authorization;
- a new epoch cannot publish before its signed rollover record is durable;
- a certificate or receipt from the prior epoch is rejected by every new
  epoch verifier, including after restart and restore;
- an old process/key cannot acknowledge writes after fencing or revocation;
- a returning old witness is quarantined until authenticated catch-up and
  explicit new-epoch admission;
- continuity-preserving and continuity-unknown bootstrap paths remain
  distinguishable in durable audit records;
- crashes at every boundary (authorization, registry commit, member
  enrollment, first publication) recover idempotently without silently
  reopening the old epoch.

The rollover authority itself becomes a critical trust root and needs
independent administration, anti-rollback durability, authenticated
approvals, audit retention, and tested disaster recovery. This protocol doesnot magically restore unavailable history or solve Byzantine compromise.Until such an authority and verifier exist, the only safe behavior after
permanent quorum loss is to remain unavailable; a manually initialized
genesis must be treated as a separately authorized new system, not recovery.


## Malformed availability selectors

The model validates the availability tuple before attempting set construction or
witness-map lookup. This ordering matters for adversarial inputs: a tuple may
contain an unhashable value (for example, a list or mapping), which previously
raised an incidental TypeError during duplicate detection instead of the
documented fail-closed ValueError. Non-string members, unknown witness IDs,
duplicates, and non-tuple selectors now share one deterministic rejection
path. The regression exercises both advance and read_committed and confirms
that rejected selectors do not mutate witness state.

This is input-boundary hardening for the in-memory research model only; it does
not change the authentication or distributed-consensus limitations above.

## Membership reconfiguration and quorum intersection (design-only)

The executable model has a fixed witness set. Replacing that set by editing a
configuration file is unsafe: two independently formed majorities need not
intersect when the old and new configurations differ. Even when each
configuration uses a strict majority internally, a write accepted by the old
set may be invisible to a disjoint majority of the new set.

A production reconfiguration protocol must make the configuration transition
itself part of the replicated, authenticated log. A conservative joint-consensus
contract is:

1. Identify the exact old configuration digest and the complete proposed new
   configuration (member IDs, public-key fingerprints, key epochs, quorum
   rule, and trust epoch).
2. Commit a joint-configuration entry only after it is acknowledged by a
   strict majority of the old configuration **and** a strict majority of the
   new configuration. Acknowledgements must bind the same entry digest and
   predecessor; counts from different entries cannot be combined.
3. While the joint entry is active, require both old and new majorities for
   subsequent commits. Do not allow a new-only majority to publish while an
   old-only majority can still accept writes.
4. Commit a final new-configuration entry under the joint rule. Only after
   that entry is durably certified may the old configuration be retired and
   new-only quorum rules become active.
5. Fence removed members and old leader epochs before admitting writes under
   the final configuration. Rejoining members must prove installation of the
   committed configuration and log prefix; they cannot vote based on stale
   local state.

This contract prevents a configuration edit from silently creating two
independent write authorities, but it is not an implementation. The actual
consensus protocol must define leader election, log matching, commit-index
rules, persistence ordering, retries, and recovery after a crash at every
configuration boundary. The adapter must authenticate member identities and
configuration digests; a model-level acknowledgement count is not proof.

Minimum adversarial acceptance matrix for a future implementation:

- old-only quorum attempts a write after joint configuration begins: reject;
- new-only quorum attempts a write before final configuration commits: reject;
- old and new majorities acknowledge different entry digests: reject;
- duplicate member IDs or key fingerprints across an invalid configuration:
  reject before mutation;
- crash after joint entry is accepted by one configuration but not the other:
  recover the prior committed configuration, never infer joint commit;
- crash after joint commit but before final commit: continue requiring both
  majorities;
- removed member or old-epoch leader attempts a post-transition write: reject;
- stale member returns after retirement: quarantine until authenticated
  snapshot/log catch-up and explicit admission;
- replay a valid certificate against a different configuration digest:
  reject, even if the sequence and checkpoint digest match.

For configurations with weighted voting, dynamic quorum sizes, or Byzantine
fault assumptions, the simple strict-majority rule above is insufficient;
the protocol needs a separately reviewed quorum-intersection proof. This
research prototype remains fixed-membership and crash-fault-only.

### Certificate-shape validation boundary

The model-level certificate verifier rejects malformed containers and acknowledgement records with False rather than leaking structural exceptions. It validates the operation identifier, immutable acknowledgement tuple, snapshot domain, witness identity membership, acknowledgement binding, and uniqueness before accepting a strict-majority shape. This remains structural consistency only: a caller able to construct model objects can still forge acknowledgements. Production must authenticate witness identity and acknowledgement bytes through the independent authority; this in-memory verifier is not a signature or Byzantine-proof check.


## Historical idempotency receipts versus the current head

An exact retry of an operation ID returns the original per-witness acknowledgements
and therefore the original quorum certificate, even if later operations have
advanced the committed head. This is intentional idempotency: the retry proves
that the original operation was accepted; it does not assert that its snapshot
is still current. The certificate verifier checks quorum shape and binding, not
freshness against the live head. Callers must perform a fresh committed read
before using a retried certificate as the current checkpoint position. The
regression `test_retry_of_historical_operation_returns_receipt_not_current_head`
pins this distinction by retrying revision 1 after revision 2 has committed.

A production adapter should expose historical operation status separately from
current-head reads (or make the result type explicitly identify a historical
receipt), so a successful idempotent retry cannot be mistaken for a current
anchor read. The model remains research-only and does not implement that API
separation.


## Certificate revision-shape invariants

A valid anchor advances its sequence by at least one for every committed
revision. Therefore every non-genesis snapshot must have a positive revision
and satisfy `revision <= sequence`; genesis is the unique zero-sequence,
zero-revision state. Certificate structure also binds the absence of an
operation ID exclusively to genesis. A non-genesis certificate without an
operation ID is malformed, even if its acknowledgements repeat an empty ID.
The model now rejects both impossible sequence/revision pairs and this missing
operation binding before counting acknowledgements. This remains structural
validation only and does not authenticate witness acknowledgements.


## Authority-domain binding in model certificates

A second replay boundary is distinct from witness membership: two independent
quota authorities can use the same human-readable witness IDs and produce
structurally identical snapshots. A certificate that binds only witness IDs,
operation ID, and snapshot can therefore be replayed into the wrong authority
instance. Every `QuorumAnchor` must be constructed with an explicit non-empty `authority_id`; there is deliberately no shared default authority. The model carries that ID on each witness acknowledgement and quorum certificate, and verification requires both the certificate and every acknowledgement to match the receiving authority. This prevents accidentally configured instances from silently sharing one model authority domain, although callers must still ensure the configured identity is unique and immutable.
The regression creates two authorities with the same member names and proves
that a certificate from one is rejected by the other.

This identifier is a domain-separation field, not authentication. A production
adapter must derive it from an authenticated, immutable system identity and
bind it together with trust epoch and configuration digest into signed
acknowledgement bytes. A caller-controlled authority string or unsigned field
can still be forged; this model does not implement signatures, key custody,
epoch rotation, or Byzantine protection.


## Mandatory authority identity on model records

The authority-domain identifier is mandatory not only when constructing a
quorum cluster, but also when constructing individual witness acknowledgements
and quorum certificates. The dataclasses deliberately provide no empty-string
default: a record must state its domain at the construction boundary, and the
verifier independently checks that the certificate and every acknowledgement
match the receiving authority. This is structural domain separation only; it
does not authenticate a caller-supplied identifier or turn model acknowledgements
into signatures.


## QuorumAnchor configuration is read-only

The in-memory QuorumAnchor now exposes witness membership, the strict-majority
threshold, authority ID, trust epoch, and configuration digest through
read-only properties backed by private attributes. This prevents accidental
public reassignment from changing the verifier's trust domain or lowering its
quorum after certificates have been issued. The regression test attempts to
replace each public property and then verifies that a normal publication still
passes current-certificate verification.

This is an API-integrity guard against ordinary attribute assignment, not a
Python security boundary: hostile code with access to the object can still
mutate private attributes or internal witness state. It also does not provide
cryptographic authentication, durable storage, or distributed consensus.

## Quorum configuration type validation

The configured quorum, when supplied, must be an actual integer and must
equal the strict-majority threshold. Boolean values and numerically equal
non-integers (for example `2.0`) are rejected rather than accepted through
Python's permissive numeric equality rules. This keeps configuration parsing
fail-closed and avoids silently normalizing a malformed quorum setting.


## Configuration-bound certificate replay regression

The authority identifier alone does not identify a fixed witness membership. Two
clusters can accidentally reuse the same authority ID and share enough witness
names to satisfy the receiver's local majority check, even when their complete
member sets differ. A certificate containing acknowledgements from the shared
members could therefore pass the old structural verifier in the wrong cluster.

The model now computes a deterministic configuration digest from the authority
ID, strict-majority threshold, and sorted complete witness-ID set. Every model
acknowledgement and quorum certificate carries that digest, and verification
requires an exact match at both levels. Sorting makes the digest independent of
configuration declaration order while still distinguishing different member
sets or quorum thresholds.

Regressions demonstrate that a two-of-three certificate cannot be replayed
between clusters with the same authority ID and two overlapping witness IDs
but different third members, while a cluster with the same membership declared
in a different order accepts the certificate.

This is structural configuration binding in an in-memory research model, not
authentication: a caller can still forge the digest and acknowledgements.
Production must authenticate the configuration digest and bind it, the trust
epoch, and each witness identity into signed durable acknowledgement bytes.
Membership changes still require a separately implemented joint-consensus
reconfiguration protocol.

## Explicit trust-epoch binding in the crash-fault model

The quorum prototype now requires a non-negative integer `trust_epoch` at
cluster construction. The epoch is included in the canonical configuration
digest and copied into every model acknowledgement and quorum certificate.
Verification checks both the certificate epoch and every acknowledgement
epoch against the receiving cluster. Thus a certificate from epoch N is
rejected by an otherwise identical verifier configured for epoch N+1, even
when authority ID, witness IDs, quorum size, operation ID, and snapshot match.

This is a verifier-side fencing/domain-separation property only. The prototype
does not implement an epoch transition, durable anti-rollback registry,
authorization of a rollover, key rotation/revocation, signed attestations, or
joint-consensus membership changes. A caller can still forge the integer,
digest, and model records. Production must obtain the active epoch from an
independent authenticated anti-rollback authority, atomically commit rollover
authorization before admitting new witnesses, and bind epoch plus membership
configuration into signed durable acknowledgement bytes. Old-epoch evidence
must remain verifiable for audit but must never authorize writes or current-head
reads after the new epoch is active.


## Quorum-authorized trust-epoch rollover prototype

The companion `quota_trust_epoch_rollover.py` prototype models a narrowly
scoped epoch transition. The current quorum first commits a domain-separated
rollover intent containing the authority ID, full configuration digest, old
and next epoch, unique transition ID, and exact predecessor snapshot. The
resulting quorum certificate is the authorization evidence. The receiving
registry checks the certificate against the previous quorum, requires it to
remain the current quorum head, recomputes the intent digest from the retained
predecessor, and accepts only a one-step epoch advance. Exact retries are
idempotent; conflicting reuse of a transition ID, stale authorization,
tampered intent, missing quorum, and epoch skips fail closed.

This is a deterministic in-memory crash-fault model, not durable activation or
cryptographic authorization. The registry and quorum state can both be
rewound by restoring their process state; acknowledgements are not signed;
there is no atomic cross-system commit between quorum authorization and new
epoch activation. Production needs a durable independent monotonic registry,
authenticated quorum evidence, crash-recoverable registration receipts,
atomic admission fencing, and an explicit recovery policy for a committed
authorization whose activation acknowledgment was lost.



## Rollover registry authority-domain binding

The epoch registry is now explicitly constructed with a non-empty authority ID.
Activation checks that the supplied previous quorum belongs to that same
authority before looking up an idempotency receipt. This ordering preserves
exact retry behavior for an already activated transition while preventing a
valid authorization from one authority from being replayed into another
authority's registry merely because both currently report the same numeric
epoch. The regression verifies that a cross-authority attempt leaves the
registry epoch unchanged and that omission/empty identity is rejected.

The authority ID is a registry namespace and domain-separation input, notauthentication. A production registry must bind this identity to an
authenticated immutable authority record and protect its own epoch/receiptstate against rollback. Membership reconfiguration remains a separate
protocol; this check does not authorize arbitrary witness-set changes.


## Fail-closed rollover authorization shape validation

The registry now validates the transition ID, strict integer epoch fields,
canonical lowercase SHA-256 intent digest, predecessor snapshot type and
field invariants, and quorum-certificate type before performing an idempotency-map lookup or digest
arithmetic. This prevents malformed reconstructed/deserialized dataclass
instances (including unhashable transition IDs) from escaping the protocol's
controlled validation path as incidental Python exceptions. Regressions assert
that malformed values are rejected without changing the active epoch or
recording a receipt. This remains input-shape validation, not cryptographic
authentication or durable state protection.


## Independent disaster-recovery authority prototype

A review of the rollover implementation exposed an architectural mismatch:
the existing `quota_trust_epoch_rollover.py` obtains authorization by advancing
the existing quota quorum. That is not a valid mechanism for exceptional
recovery after permanent loss of that quorum. If the old quorum is unavailable,
it cannot authorize itself; if it is available, its vote is not independent of
the failure domain being replaced.

The new `quota_recovery_authority.py` model separates the recovery quorum
from the old application/quota quorum. The recovery intent binds the old
authority ID and configuration digest, prior and next trust epochs, the
complete new configuration digest, a unique transition ID, and one of two
explicit continuity states:

- `preserved`: a validated last checkpoint tuple is included;
- `unknown`: no old checkpoint is claimed, so the new epoch cannot imply
  continuity with the unavailable history.

The independent recovery authority requires its own strict majority and
produces a model certificate. The activation registry is pinned to the exact
old authority/configuration and accepts only the next epoch; it records the
new configuration digest and rejects a second configuration for the same
source epoch. It does not call, read, or require availability from the old
quorum. The prototype also refuses to combine witnesses that report different
predecessor tuples, avoiding a partial local update from a mixed recovery
view.

This is still a deterministic in-memory crash-fault model. Its acknowledgements
are not signatures, its state can be rolled back with process memory, and it
does not implement durable storage, Byzantine tolerance, key revocation,
operator identity, or atomic admission of new production witnesses. A real
recovery authority must be separately administered and anti-rollback durable;
its approvals and witness acknowledgements must be authenticated, and the
new membership must remain fenced until the recovery record is durably
committed and independently verified.

Focused regressions cover recovery without an old-quorum dependency, independent
majority loss, source/configuration mismatch, continuity-shape validation,
configuration equivocation, transition-ID conflict, and mixed-predecessor
rejection. The executable prototype intentionally makes no production-readiness
claim.


## Recovery certificate malformed-shape boundary

Static review found that the independent recovery authority's certificate verifier
built a set of acknowledgement witness IDs before validating their types. A
reconstructed acknowledgement containing an unhashable witness ID, a non-record
object, or a malformed acknowledgement container could therefore raise an
incidental exception instead of returning a controlled rejection.

The verifier now requires an immutable tuple of acknowledgement records and
validates each record's witness identity, membership, strict integer sequence,
and canonical digest before set construction or state lookup. It also rejects
boolean-as-integer sequence values and malformed certificate containers before
comparing the certificate with its retained receipt. New adversarial regressions
cover non-record acknowledgements, list containers, unhashable member IDs,
boolean sequence values, and malformed acknowledgement digests.

This is structural input validation only. It does not authenticate acknowledgements,
make the in-memory receipt registry durable, or prevent rollback of the recovery
authority's own state. Automated execution remains subject to exact-head CI.



## Independent recovery quorum transition serialization

Adversarial concurrency review found that `RecoveryQuorum.authorize()` checked
that all selected witnesses shared one predecessor and then updated their
states without a lock. Two callers could therefore both observe the same
predecessor, interleave per-witness updates, and return certificates whose
acknowledgements no longer matched one consistent retained majority state.

The in-memory recovery authority now serializes predecessor validation,
witness updates, and receipt retention under one re-entrant lock. Certificate
verification uses the same lock so it observes a consistent state snapshot.
A barrier-synchronized two-publisher regression races distinct transition IDs
from the same predecessor and requires exactly one certificate; the loser
must fail with predecessor mismatch, without partially overwriting the winner.

This closes only a process-local race in the research model. A production
multi-process or multi-host recovery authority still requires a durable,
linearizable quorum transaction (or consensus state machine); a Python lock
does not coordinate independent processes, survive restart, authenticate
witnesses, or provide anti-rollback durability. Automated test execution
remains subject to exact-head CI.



## Pin the independent recovery authority at activation

Adversarial review found a missing trust-root selection step in
`RecoveryEpochRegistry.activate()`: the caller supplied the
`RecoveryQuorum` object to verify the certificate, but the registry had no
preconfigured recovery-authority identity or membership digest. Consequently,
any separately constructed recovery quorum with its own internally valid
majority could present a certificate for the same source authority and epoch.
A verifier must not let the untrusted activation caller choose which authority
is trusted.

The registry constructor now requires both the expected recovery authority ID
and its complete recovery configuration digest. Activation checks both against
the supplied quorum before certificate verification, idempotency lookup, or
state mutation. The registry also serializes activation and receipt handling
under a process-local lock, so concurrent retries cannot interleave its
epoch/configuration/receipt update.

Regressions prove that an otherwise valid certificate from an unpinned recovery
authority is rejected without changing the active epoch, new configuration,
or receipt map, and that the registry cannot be constructed without an explicit
recovery-authority pin.

This is explicit trust-root pinning in an in-memory model, not a secure
provisioning mechanism. Production must provision the expected recovery
authority identity and configuration digest through an independently
authenticated administrative trust path, protect that pin and registry state
against rollback, authenticate witness acknowledgements, and make activation
durable and linearizable across processes. The local lock is not distributed
consensus and does not protect against a compromised or reconfigured pinned
authority.

## Recovery registry trust-root constructor contract

The independent recovery registry must be constructed with both the expected
recovery authority ID and its complete configuration digest. These values are
mandatory trust-root pins, not optional metadata: the registry compares them
with the supplied recovery quorum before certificate verification, receipt
lookup, or activation mutation. Empty authority IDs and malformed digests are
rejected during construction.

The regression suite exercises the actual constructor path, including valid
pinned construction, omitted required pins, and malformed pin values. This
guards against a refactor that references the trust-root variables internally
but accidentally omits them from the public constructor signature. The
prototype remains process-local and does not authenticate how the pins were
provisioned; production provisioning must be controlled by an independently
authenticated configuration authority.

## Atomic certificate verification and epoch activation

A further concurrency boundary exists between the recovery quorum and the
activation registry. Verifying a certificate under the quorum's lock and then
releasing that lock before updating the registry is insufficient: another
authorization can advance the same witness majority after verification but
before activation commits. The registry could then accept a certificate that
is no longer current at the authority.

The prototype now holds the recovery quorum's transition lock continuously
from current-certificate verification through the registry's epoch/configuration
and receipt mutation. The registry lock is acquired first, followed by the
quorum lock; quorum authorization never acquires the registry lock, avoiding
an inverse lock order in this model. A deterministic threaded regression pauses
after successful verification and proves a competing authorization cannot
advance the quorum until activation commits.

This is only an in-process critical section. A production implementation must
make certificate validation and registry activation one linearizable,
durably committed operation in the independent recovery authority's protocol;
a process-local Python lock is not a distributed transaction or crash-atomic
commit.


## Process restart and certificate freshness boundary

The model's witness state is process-local. Constructing a new
`QuorumAnchor` recreates every witness at canonical genesis; no witness
snapshot or receipt is persisted. The restart regression deliberately
demonstrates that a certificate from the previous instance still passes
`verify_certificate()` when the authority, membership, and trust epoch match,
while the newly constructed witnesses report genesis.

This is not contradictory: `verify_certificate()` checks certificate shape
and model-domain fields only. It does not query a durable witness quorum,
authenticate signed acknowledgements, or prove that the certificate is the
latest committed state. A production recovery decision must obtain a fresh
majority read from independently durable witnesses and validate authenticated
evidence against the pinned authority/configuration and anti-rollback policy.
Never use this in-memory verifier as a restart or freshness check.

## Independent recovery witness catch-up boundary

The recovery quorum accepts a strict majority of currently available witnesses.
If a transition commits on only that majority, an unavailable member retains
its older predecessor. Retrying the same transition ID returns the retained
certificate (idempotent operation history); it does not synchronize the absent
member. A later write that selects both current and stale members fails closed
on predecessor mismatch, while the exact committed majority can continue.

This is an intentional safety boundary, not an implemented repair protocol.
Do not "fix" it by overwriting a stale witness from an arbitrary caller or by
counting a stale acknowledgement toward a majority. A production rejoin flow
must first obtain an authenticated, fresh committed snapshot from a current
majority, verify authority/configuration and fencing epoch, then install that
snapshot through a separately authorized and durable catch-up operation.
Rejoining must be fenced against concurrent writes (for example, by a
linearizable compare-and-swap on the committed head); otherwise the copied
snapshot can become stale during installation. If safe catch-up cannot be
established, keep the member excluded and require explicit reconfiguration or
operator recovery. The prototype intentionally does not implement this flow.

The regression pins the current behavior: a lost-response retry is idempotent
but does not heal the unavailable member; a mixed current/stale selection is
rejected without partial mutation; and the current strict majority can
continue without treating the stale member as current.

## Recovery operation receipts are not current-head reads

The recovery authority retains idempotency receipts by transition ID. Once a
later transition advances the witness majority, retrying an earlier transition
ID still returns the original certificate. This is correct operation-history
behavior: the receipt proves what that transition previously committed, but
does not prove that its certificate is still the current quorum head.

Callers must not infer freshness from a successful idempotent retry. A current
activation decision must separately validate the returned certificate against
the live authority head (as `verify_current()` does in this in-memory model),
or perform a fresh authenticated majority read in a production implementation.
A production API should make the distinction explicit, for example by
separating a historical `OperationReceipt` result from a `CurrentHead` read,
so callers cannot accidentally treat replay success as freshness evidence.
The regression commits two transitions, retries the first, and pins the
expected distinction: the first receipt is returned unchanged but is no longercurrent, while the second certificate remains current.

## Strictly validate mutable recovery witness sequence state

Adversarial review found a Python-specific validation hazard in the recovery
authority. Python treats `bool` as a subclass of `int`, and tuple equality
also treats `True == 1`. A caller-corrupted witness state of
`(True, digest)` could therefore compare equal to a valid sequence-1 head.
Without strict field validation, the current-certificate verifier could accept
that malformed state; a later authorization could also derive its next
sequence from the boolean value.

The research model now validates each selected witness record before using it
as a predecessor, requiring a two-element tuple, a non-boolean non-negative
integer sequence, and a canonical SHA-256 digest. Current-certificate
verification applies the same validation before comparing witness state.
Regressions corrupt a current witness sequence to `True` and verify that
freshness validation fails closed, then corrupt all selected predecessor
sequences and verify that a new authorization fails without changing the
corrupted state or retained receipt map.

This protects the model's in-process invariant against malformed mutable
records; it does not make the state immutable, durable, authenticated, or
rollback-resistant. Production witnesses still require authenticated durable
state and a linearizable quorum read/commit protocol.


## Whole-authority rollback can replay a superseded recovery authorization

A focused negative control now snapshots the complete in-memory recovery authority
(witness states plus its transition-receipt registry) after one valid recovery
transition. It then commits a later transition, confirms the first certificate
is no longer current, and restores the older mutually consistent snapshot. The
first certificate becomes current again because every local record that could
prove the later transition existed was rolled back together. Reconstructing the
epoch registry from its pre-activation backup then accepts the replayed
certificate.

This is not a quorum-intersection failure: a strict majority of witnesses can
all be consistently stale after a coordinated restore. Nor can a receipt ledger
inside the same backup domain detect the restore. The recovery protocol needs
an independently administered monotonic checkpoint outside every authority,
registry, witness, and backup restore domain. It must bind at least the recovery
authority/configuration identity, committed sequence, intent digest, and
transition ID; activation must compare the certificate against that current
external head and fail closed on any lower sequence or digest mismatch. If the
external checkpoint is unavailable, recovery must stop rather than reset it
from the restored authority. If the external checkpoint is also restored, the
system has lost its independent trust root and cannot prove rollback.

The regression deliberately restores private in-memory dictionaries to model
this coordinated rollback; it does not implement backup serialization or a
production anti-rollback service. A real implementation still needs
cryptographically authenticated witness evidence and an atomic/linearizable
protocol coupling authority commit, external monotonic checkpoint advancement,
and epoch activation, including crash recovery for partial completion.


### Independent checkpoint as a cross-domain rollback detector

The coordinated-restore regression now composes the recovery-authority model
with the separate monotonic-witness model. After the recovery authority commits
a second transition, the test retains that later head in a `WitnessRecord` that
is explicitly outside the simulated backup. It then restores every mutable
recovery-authority state and receipt to the older snapshot. The old certificate
again passes the authority's local current-state verifier, and a registry
restored from its pre-activation state accepts it; however, comparing the
restored authority head with the untouched external checkpoint returns
`fail_closed_anchor_rollback`.

This is a detection proof at the model boundary, not yet an enforced activation
protocol: the test intentionally demonstrates that the registry can still
accept the replay if a caller omits the external comparison. Production must
make the external monotonic-head comparison mandatory inside the same
serialized activation command, not an optional caller-side preflight. The
checkpoint must be independently administered and durably monotonic across
restores; if it is restored alongside the authority, both models can agree on
stale history and rollback becomes undetectable. Cross-service crash handling
must also define durable ordering and retry semantics so that an advanced
external head cannot be silently ignored or reset after a partial activation.


## Mandatory external checkpoint at recovery activation

The registry now exposes `activate_with_external_checkpoint()` as the guarded activation path. It requires an explicit `WitnessRecord` read from the independently administered monotonic checkpoint. While holding the registry lock and the recovery-quorum transition lock, it first verifies the certificate against the current recovery majority, then compares the certificate's sequence, intent digest, and transition ID with the external record. Only an exact match may mutate the active epoch, configuration, or receipt map. Rollback, an authority head ahead of the witness, a same-revision fork, and malformed witness records fail closed without partial registry mutation.

The negative-control test restores all recovery-quorum witness state and receipts to an older mutually consistent snapshot while retaining a later external head. The restored authority's local verifier again accepts the old certificate, but the guarded activation path rejects it as `fail_closed_anchor_rollback`. Separate regressions pin the matching-head success path, unwitnessed advance, same-revision fork, and malformed-record rejection.

The older `activate()` method remains an intentionally unanchored model primitive for isolated authority/registry experiments; it is not a safe production activation API. Production callers must expose only the guarded path and must not permit callers to bypass the external check.

This change enforces the comparison in the activation call, but it does not solve cross-service atomicity. The external read can race with another authority transition unless the real protocol binds the witness head to the same linearizable command or uses a reservation/CAS protocol. Crash ordering must be explicit: if the recovery authority commits before the external checkpoint advances, activation must remain blocked as an unwitnessed advance; if the external checkpoint advances first and the authority commit never happens, the system needs an authenticated, idempotent recovery/retry path rather than rolling the witness back. The Python locks cover only this in-memory model and do not provide distributed transactions, authentication, durability, or quorum consensus.


## External checkpoint activation lock boundary

The guarded recovery-activation regression also pauses after the independent
checkpoint comparison has succeeded but before the registry commits its new
epoch. A competing recovery-quorum authorization must remain blocked until
that activation critical section finishes. This pins the local model's lock
ordering across certificate freshness verification, external-head comparison,
and registry mutation; it prevents a local concurrent writer from advancing
the recovery quorum in the check/commit gap.

This is only an in-process serialization property. The external witness read is
still supplied as a value and is not authenticated or transactionally coupled
to the registry write. A production adapter must provide a linearizable
cross-service protocol (or a durable intent/commit/recovery state machine) so
that checkpoint advancement, activation, retries, and crash recovery have one
unambiguous commit point. The test does not establish that distributed
guarantee.


## Cross-service activation: proposed durable commit protocol

The in-process guard is not sufficient when the external witness and epoch registry are separate services. A production design must not implement this as "read witness, compare, then write registry": the witness can advance after the read, the registry can crash after its write, and a caller can lose the response. The read and registry mutation need one recoverable protocol with a single authoritative commit decision.

A conservative design is a witness-coordinated activation intent:

1. **Prepare:** the registry validates the recovery certificate and writes a durable PREPARED record keyed by the transition ID. It binds the exact source authority/configuration, prior and target epoch, recovery authority and configuration, certificate digest, expected witness predecessor, and target witness tuple. No active epoch changes in this step.
2. **Witness CAS:** the external witness atomically compares its current tuple with the prepared predecessor and records the activation transition ID, certificate digest, target epoch, and target tuple. It returns an authenticated durable receipt. Repeating the exact CAS with the same transition ID and bytes returns the same receipt; reusing the ID with different bytes is a hard conflict.
3. **Commit:** the registry verifies the authenticated witness receipt against the prepared record, then atomically changes the active epoch/configuration and marks the record COMMITTED. The receipt is retained with the registry transition record.
4. **Recovery:** after restart, a PREPARED record is never treated as active. The registry queries the witness by transition ID. A matching committed witness receipt allows it to finish the exact registry commit; an explicit witness rejection/absence allows safe abort only if the witness protocol proves that the transition ID was not committed and cannot later appear. An unavailable or ambiguous witness leaves activation pending and blocks conflicting transitions. A COMMITTED registry record is an idempotent success only when its retained receipt and target fields match exactly.

This ordering makes the external witness the durable commit authority for the transition. It also means witness CAS may succeed while the registry is down; the recovery procedure must finish that same transition rather than roll the witness back. A timeout is an unknown outcome, never proof of failure. Do not start a new transition ID to "retry" an ambiguous operation.

### Required crash and concurrency matrix

| Failure boundary | Durable state after restart | Required behavior |
| --- | --- | --- |
| Before registry prepare | No intent, no witness change | Retry may prepare normally |
| After prepare, before witness CAS | PREPARED, witness predecessor unchanged | Query/retry exact CAS; no activation |
| Witness CAS committed, response lost | PREPARED, witness has receipt | Query by ID and finish same commit |
| Witness CAS rejected due predecessor mismatch | PREPARED, no matching receipt | Abort only with definitive non-commit evidence; otherwise remain pending |
| After witness receipt, before registry commit | PREPARED, witness receipt durable | Finish registry commit idempotently |
| Registry commit durable, response lost | COMMITTED, receipt retained | Exact retry returns committed result |
| Two different activations race from one predecessor | At most one witness CAS commits | Loser remains uncommitted; never infer success from local prepare |
| Witness unavailable during recovery | Registry may remain PREPARED | Fail closed; do not activate or discard ambiguous intent |
| Registry restored behind witness | Old registry state plus newer witness receipt | Reconcile by authenticated receipt; never lower witness or silently reopen prior epoch |

The design still requires the witness to provide authenticated identity, durable idempotency-key uniqueness, linearizable compare-and-swap, and a queryable receipt ledger. If the witness can forget a committed transition ID, or if the registry can be restored without its durable prepare/commit journal, the protocol loses its recovery guarantee. The registry journal and witness must have independent anti-rollback durability and an explicit membership/key epoch. This is a protocol sketch, not an implemented consensus algorithm or proof of cross-service atomicity.


## Executable cross-service activation probe

The design above now has a deliberately small executable counterpart in
`research_prototypes/quota_cross_service_activation.py`, with focused cases
in `tests/test_quota_cross_service_activation.py`. The probe separates the
registry journal from the external witness object and models three durable
boundaries: PREPARED intent, witness CAS receipt, and registry COMMITTED receipt.

The tests specify that PREPARED never changes the active epoch; a crash after
witness CAS is recovered by querying the same transition ID; exact witness
retries return the original receipt; conflicting reuse and stale predecessors
fail closed; and a receipt that does not exactly match the prepared intent
cannot activate the registry. The two service objects are retained across
coordinator restart to model surviving durable state.

This is an in-memory state-machine probe only. It does not serialize state,
survive an actual process or machine restart, authenticate receipts, establish
linearizability, or provide independent anti-rollback durability. Its
`ExternalWitness` lock and receipt map are test scaffolding, not a production
witness implementation. Pytest/Ruff and exact-head CI must be run separately;
no execution result is implied by adding these tests.


A second hardening pass on the executable probe validates receipt structure at
the registry boundary: the transition identity must agree with the embedded
activation, and the witness revision must be a positive integer (with
`bool` explicitly rejected despite Python's integer subclassing). Additional
regressions cover malformed revision values, mismatched receipt identity, and
a caller retry after the registry commit has already succeeded but its
response was lost. These checks constrain the model's input boundary; they do
not authenticate the receipt or prove that a remote witness actually issued it.


### Registry restore with a missing transition journal

The executable probe now pins the difficult restore case separately from an
ordinary coordinator restart. The external witness retains a committed
transition receipt and its advanced head, while a newly restored registry has
only the older active epoch/configuration and has lost both PREPARED and
COMMITTED records. In that state, `recover(transition_id)` deliberately
returns no result: the registry must not infer authority to activate solely
from an otherwise well-formed witness receipt when its own durable intent and
certificate binding are absent. It also cannot roll the witness back; a new
transition prepared from the stale predecessor is rejected by witness CAS.

This is a fail-closed availability gap, not a complete restore protocol. A
production registry needs an independently recoverable, authenticated source
for the missing transition intent (for example, a durable certificate/intent
archive bound to the witness receipt and authority membership epoch), plus a
reconciliation procedure that validates that evidence before reconstructing
PREPARED state. Blindly importing every witness receipt would turn the
witness's receipt ledger into an unauthenticated command queue. The regression
models the safe refusal and stale-predecessor rejection; it does not implement
or prove the proposed reconstruction mechanism.

## Certificate shape versus current-state verification

`verify_certificate()` checks only the structure and configuration scope of a
certificate. It intentionally does not prove that the local witness set still
retains or endorses that state; a certificate from before a process restart can
remain shape-valid even when every restarted in-memory witness is at genesis.

The prototype now exposes `verify_current_certificate()` as a separate, stricter
operation. It first checks certificate shape, then performs a fresh majority
read from the selected live witness set and requires the exact snapshot and
operation ID to match. It returns false when no majority is available or when
the certificate is stale. This prevents callers from confusing a structurally
well-formed historical certificate with a currently quorum-endorsed state.

This is only a local model-level freshness check. It depends on the same
in-memory witness objects and does not authenticate acknowledgements, survive
rollback/restart, or establish a remote linearizable read. Production freshness
must come from authenticated, durable witness reads in the pinned trust epoch.

## Cross-service activation must verify witness receipt provenance

Adversarial review found that the executable `ActivationRegistry.commit()`
previously validated only the shape and prepared-intent binding of a
`WitnessReceipt`. Because the receipt is a caller-constructible dataclass, a
caller could fabricate the matching transition ID, activation, and positive
revision, then advance the active registry epoch without any external witness
having committed the compare-and-swap.

The probe now requires `commit(receipt, witness)` and checks that the supplied
witness's retained receipt for that transition ID exactly equals the candidate
before mutating the registry. The normal activation and recovery paths pass the
witness explicitly. Regressions cover both a structurally valid but never
issued receipt and a receipt issued by a different witness; both leave the
active epoch unchanged and preserve the prepared intent.

This closes the model's receipt-provenance gap only within the in-memory
experiment. A real adapter must authenticate witness identity and signed
receipt bytes, bind them to the prepared intent and key/configuration epoch,
and query a durable independently administered witness. An object lookup in a
Python model is not cryptographic authentication, remote identity proof,
durable anti-rollback, or a distributed atomic commit.

## Reconstructing registry intent after local journal loss

The cross-service activation probe now models a third independently retained
record: an `IntentArchive` representing the trusted authority's authorized
intent archive. Normal activation records the authorized intent before local
PREPARED state and before witness CAS. The registry pins an authority epoch and
will prepare only an exact archived activation from that epoch.

After registry journal loss, recovery is permitted only when all of the
following match: (1) an archived authorized intent exists for the transition,
(2) the intent's authority epoch equals the registry's pinned epoch, (3) the
external witness retains a receipt for the same transition and exact activation
payload, and (4) the intent source epoch equals the restored registry's active
epoch. Only then does the model reconstruct PREPARED and commit the receipt.
Missing archive evidence, missing witness receipt, authority-epoch mismatch,
payload mismatch, or stale source epoch all fail closed without changing the
active registry state.

This is a protocol shape, not a production trust implementation. The in-memory
`record_authorized()` method stands in for an authenticated authority service;
it does not implement signatures, access control, durable storage, or proof of
certificate validity. Production must make the archive append-only and
independently durable, authenticate the issuer and record bytes, bind the
certificate digest to the transition and authority membership epoch, and
prevent archive rollback. The archive must not accept arbitrary client writes;
otherwise it becomes exactly the unauthenticated command queue this recovery
rule is designed to avoid. Recovery remains unavailable when independently
verifiable intent evidence is missing.
