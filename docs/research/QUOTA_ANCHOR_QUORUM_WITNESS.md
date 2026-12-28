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
