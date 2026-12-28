# Recovery quorum intersection: static safety and liveness bounds

## Research question

What does a majority quorum actually guarantee for an independently retained
recovery witness, and how does that guarantee change when the fault model
includes Byzantine or rollback-capable members rather than crash-only nodes?

## Result

For a membership set of size N and fixed quorum size q, any two q-member
subsets intersect in at least:

    max(0, 2q - N)

This is a set-theoretic lower bound, not a consensus protocol. If up to f
members in that intersection may equivocate or lose durable state, the
conservative honest-intersection lower bound is:

    max(0, 2q - N - f)

To guarantee at least one honest member in every pairwise quorum intersection,
choose:

    q >= floor((N + f) / 2) + 1

That condition is only an intersection condition. It does not establish that
an honest member actually persists a promise, rejects stale epochs, authenticates
votes, or survives disaster recovery.

## Example matrix

| Membership N | Fault budget f | Majority q | Minimum intersection | Minimum honest intersection | q for >f intersection |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 0 | 2 | 1 | 1 | 2 |
| 4 | 1 | 3 | 2 | 1 | 3 |
| 5 | 1 | 3 | 1 | 0 | 4 |
| 7 | 2 | 4 | 1 | 0 | 5 |
| 7 | 2 | 5 | 3 | 1 | 5 |
| 10 | 3 | 6 | 2 | 0 | 7 |

The 5-node example is the key caution: a strict majority of three is enough
for crash-fault intersection, but one faulty member can occupy the entire
intersection. Raising q to four restores a non-faulty intersection under the
stated f=1 bound, at the cost of reducing crash availability from two
unavailable nodes to one.

For a 7-node membership with f=2, q=5 yields an intersection of at least
three, leaving at least one member outside the faulty budget. q=4 does not.

## Liveness is a separate calculation

A round can form a quorum only when at least q members are available. The
maximum number of unavailable members tolerated by that fixed threshold is
N-q. Raising q to improve intersection therefore reduces the availability
margin. The prototype reports both values instead of collapsing safety and
liveness into a single PASS/FAIL flag.

A membership reconfiguration is especially sensitive: quorum sizes from two
different configurations must not be compared as if they belonged to one
fixed N. A safe reconfiguration protocol needs an explicit joint-consensus or
equivalent transition rule; this calculator does not model reconfiguration.

## Prototype and tests

- `research_prototypes/quorum_intersection.py` implements strict input
  validation, majority thresholds, pairwise intersection bounds, honest
  intersection bounds, and current-round availability analysis.
- `tests/test_quorum_intersection.py` covers 3/4/5/7/10-member examples,
  crash-availability versus intersection separation, and malformed values
  including bool-as-int rejection and unknown unavailable members.
- The model is deterministic and standard-library-only; tests use pytest.

## What this does not prove

This is not Raft, Paxos, Viewstamped Replication, PBFT, or a production quorum
implementation. It does not simulate message delay, partitions, leader
election, durable write ordering, torn writes, vote signatures, key rotation,
membership changes, or correlated backup restoration. In particular, quorum
intersection is useless if the intersecting node can have its durable promise
rolled back or if callers can forge an acknowledgement.

A production recovery authority still needs:

1. authenticated, authority-scoped acknowledgements bound to configuration,
   epoch, operation ID, predecessor, target digest, and receipt;
2. durable monotonic promises/fencing state, with crash-safe commit semantics;
3. a linearizable quorum read/CAS boundary and idempotent operation receipts;
4. a membership-change protocol that preserves overlap across configurations;
5. failure-injection tests on the actual storage and deployment topology.

## Acceptance boundary

The prototype is research evidence about static set geometry only. It must not
be used to select production quorum parameters without an explicit fault model,
measured availability requirements, authenticated member identities, and a
durable consensus design. No runtime, schema, API, authorization, workflow, or
deployment behavior is changed by this research.
