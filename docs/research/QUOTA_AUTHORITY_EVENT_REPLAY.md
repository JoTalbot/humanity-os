# Quota authority event replay and projection recovery

## Research question

Can a rebuildable local quota projection recover from a stale backup without
silently skipping authority transitions, resurrecting released capacity, or
advancing its checkpoint ahead of durable projected rows?

## Prototype

- `research_prototypes/quota_authority_event_replay.py` models an authority
  reservation ledger and a separate local projection.
- Each successful hold or lifecycle transition appends a full-state event in
  the same `BEGIN IMMEDIATE` transaction that changes the authority row.
- Events receive one global monotonic sequence. The projection applies bounded
  pages and commits all row upserts plus its last-applied sequence atomically.
- Replaying an already-applied prefix is idempotent, but its event envelope is
  still validated before the replay is skipped. A gap, malformed event, or
  invalid state rejects the page and rolls back every write in that page.

## Invariants under test

1. A reservation mutation and its corresponding event are one authority commit.
2. Event sequence is strictly contiguous; a missing sequence blocks replay.
3. Projection rows and the checkpoint advance in one local transaction.
4. Replaying an old prefix cannot regress a newer projection row.
5. A restored stale projection can replay the retained suffix to current state.
6. Released reservations remain released after replay and do not consume quota.

## Experiments

The tests cover bounded replay, stale-checkpoint recovery, duplicate-page replay,
sequence gaps, malformed new events and malformed duplicate-prefix events,
idempotent hold retries, and the final release transition. The test suite does
not claim a process-kill test at every SQLite fsync boundary or a benchmark
result.

## Important limitations

- The event log is retained indefinitely in this prototype. Production requires
  bounded retention plus a trusted snapshot/bootstrap protocol; deleting old
  events without a verifiable snapshot would make older checkpoints unrecoverable.
- A single SQLite file serializes writers on one host. This does not provide
  multi-host consensus, replication, leader fencing, or failover durability.
- The event stream and reservation rows share one trust domain. A privileged
  writer able to rewrite both can forge history; independent integrity anchors
  and administrative access controls remain separate requirements.
- A backup of the projection must preserve its checkpoint and rows from the
  same SQLite snapshot. If they are restored inconsistently, replay should fail
  closed rather than infer missing history.
- A production feed needs authenticated pagination, retention guarantees,
  snapshot checksums, key rotation, tenant-scoped authorization, and operator
  recovery procedures.

## Decision

Keep this design research-only. It gives the existing external-authority
prototype a concrete sequence-contiguous recovery model, but it does not prove
distributed atomicity or justify production integration. Before implementation,
compare full retained history against signed snapshot-plus-delta recovery under
backup rollback, event retention gaps, and authority restore scenarios.


## Adversarial follow-up

A duplicate event at or below the projection checkpoint was previously skipped
before validating its payload. That made a malformed replay appear successful,
even though it did not mutate the projection. The replay path now validates the
event mapping, sequence, state, identity fields, and positive integer amount
before treating an old sequence as an idempotent replay. Replay pages also reject
duplicate sequence numbers after the pre-page checkpoint and reject old-prefix
events that appear after a new event. This prevents a conflicting second copy
from being silently skipped after the first copy advances the in-memory page
checkpoint. Regressions assert malformed prefix input and duplicate in-page
sequences are rejected without changing the durable checkpoint or projected row.

This is structural validation, not cryptographic history verification: an
attacker able to rewrite a well-formed old event can still supply a different
payload that is ignored as already applied. Detecting conflicting historical
payloads would require retaining per-sequence digests or an independently
authenticated event chain, which is outside this prototype.


## SQLite operating envelope

The prototype uses `BEGIN IMMEDIATE` to acquire its write transaction before
reading and mutating authority state. SQLite documents that this starts a
write transaction immediately and can return `SQLITE_BUSY` when another
writer is active. SQLite serializes writes: only one writer can modify a
database at a time. The prototype therefore models a single-writer admission
authority, not parallel write scaling.

WAL mode does not change that single-writer constraint. SQLite's WAL
documentation also requires participating processes to share the same host;
WAL is not supported over a network filesystem. Long-lived readers can delay
checkpoint progress. These constraints must be included in any performance
study and deployment decision.

References:

- [SQLite transaction control](https://www.sqlite.org/lang_transaction.html)
- [SQLite isolation and write serialization](https://www.sqlite.org/isolation.html)
- [SQLite write-ahead logging and checkpointing](https://www.sqlite.org/wal.html)


## Lifecycle validation follow-up

The projection now validates the reservation state machine as well as event
shape and identity. A newly observed reservation must begin in `held`; later
events must follow the only permitted transitions: `held` to `committed`,
`committed` to `release_pending`, and `release_pending` to `released`. A
well-formed but impossible transition is rejected before the page checkpoint
advances, and the surrounding transaction rolls back all earlier writes in
that page. This is structural consistency checking, not authentication: an
attacker able to rewrite the entire event stream into a different but valid
history still requires an independent integrity mechanism to detect.
