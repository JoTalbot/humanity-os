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
