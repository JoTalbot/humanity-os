# Durable SQLite attempt journal — research prototype

Decision: implement

## Decision scope

Implement the isolated SQLite research prototype in
`research_prototypes/outbox_durable_attempt_journal.py` and its deterministic
regressions. This is a decision to implement a testable persistence experiment,
not to adopt a production Outbox, enable provider dispatch, approve a side-effect
contract, or change retry behavior. The product still has no production Outbox
runtime or approved provider adapter contract.

This follow-up addresses the remaining evidence gap recorded in Issue #3039:
the signed per-attempt timing chain can be correct in memory while a restarted
caller loses the attempt count or trusted chain head and mistakenly treats a
later retry as the first transmission.

## Prototype contract

- Operation identity, idempotency key, and exact scope are created once and
  remain immutable.
- Each append allocates the next attempt index while holding
  `BEGIN IMMEDIATE`; callers cannot choose or reuse an index.
- The signed `TimedAttempt` record, immutable record row, attempt count, and
  chain-head digest are advanced in one SQLite transaction.
- The append must commit and return before the caller starts transport. The
  committed record is a conservative `send-may-have-started` marker; it does
  not prove that bytes left the process or reached a receiver.
- Reopening the database loads records and count/head from one read snapshot,
  verifies row indexes and digests, then runs the existing HMAC chain verifier
  before exposing the history to the negative-lookup classifier.
- SQLite is configured for WAL and `synchronous=FULL` on each connection.
  Concurrent local connections serialize writers and allocate distinct indexes.

## Crash and tamper coverage

The focused tests exercise:
- restart after two committed attempts and re-use of the recovered count/head
  as inputs to the negative-lookup finality classifier;
- process exit after record insertion but before metadata update;
- process exit after metadata update but before commit;
- process exit immediately after commit;
- truncated rows, altered signed payloads, and concurrent appenders;
- the SQLite WAL/FULL profile.

The crash tests use process termination at transaction boundaries. They do not
simulate sudden power loss, storage-controller cache loss, filesystem failure,
or every VFS/filesystem combination.

## Critical trust boundary

The count and head are stored in the same SQLite database as the records. This
makes their normal updates atomic, and detects accidental truncation or
inconsistent edits, but it does **not** detect a coordinated rollback of the
entire database (records, count, and head together). A production design needs
an independently retained monotonic anchor or another reviewed anti-rollback
authority, with its own cross-store crash protocol. No such authority is
implemented here.

HMAC verification also depends on a stable trusted key supplied by the caller.
This prototype does not implement key custody, rotation, revocation, adapter
attestation, clock attestation, or provider capability verification. A valid
signature proves only that a holder of the test key signed the record.

## Safety and non-goals

- No production source, schema, API, worker, scheduler, retry policy, or
  provider adapter is changed.
- No provider, credential, network endpoint, or real delivery is contacted.
- No automatic replay or exactly-once claim is introduced.
- A missing, malformed, truncated, or unverifiable history must block the
  caller from deriving safe negative-lookup finality.
- WAL is a same-host local-filesystem deployment profile, not a multi-host or
  network-filesystem guarantee.
- A green synthetic test suite would not establish power-loss durability or
  production acceptance.

## Reproduction

```bash
pytest -q tests/test_outbox_durable_attempt_journal.py
```

Production adoption remains blocked on an owner-approved Outbox/provider
contract, an independently retained anti-rollback anchor, reviewed key and
adapter provenance, clock-source guarantees, provider-specific capability
evidence, and fault injection against the real store plus a durable fake
receiver.


## Later-retry finality regression

A focused adversarial regression now separates the age of the first attempt
from the age of a later retry. It verifies that an old first attempt cannot
make a negative lookup final while the latest retry remains inside its own
in-flight/replication/clock/margin bound, and that finality becomes available
only after that later attempt ages past the bound. This is still synthetic
evidence; it does not establish provider behavior or production acceptance.
