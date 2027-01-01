# Outbox attempt-journal crash recovery: synthetic fault-injection model

Status: research-only. This fixture uses a temporary SQLite database and caller-supplied anchor values. It does not contact a provider, modify production dispatch, or authorize retries.

Decision: close — the fault-injection question is answered; do not promote this synthetic anchor model into production. Reopen research only when an independently durable, rollback-resistant anchor protocol can be evaluated.

## Question

Can a process restart safely reconstruct the attempt count and chain head after interruption at different persistence boundaries?

## Model

The prototype stores each attempt row and the SQLite-local journal head in one transaction. Each row is linked to the prior digest. Recovery checks:

- contiguous zero-based attempt indexes;
- previous-digest linkage and recomputed row digests;
- agreement between the rows and SQLite-local head/count;
- agreement with an independently supplied `JournalAnchor`.

The external anchor is deliberately not stored in the same SQLite database. If it were, truncating or rolling back that database could roll back both the journal and its supposed authority.

## Fault-injection outcomes

| Interruption point | Reopened database | Expected result |
|---|---|---|
| After row insert, before SQLite commit | Transaction rolled back | Previous anchor still verifies |
| After SQLite commit, before external anchor publication | New row and local head exist; external anchor is old | `external_anchor_mismatch`; fail closed |
| After external anchor publication | New row and anchor agree | Recovery verifies |

Additional tests mutate a payload, truncate a row, and attempt to append with a stale anchor. Each condition must be rejected.

## Important boundary

This fixture models the split-commit window; it does not solve it. A real design needs an independently durable, rollback-resistant anchor publication protocol, crash-safe ordering, fsync and directory durability guarantees, key rotation and recovery, and a justified clock/timestamp provenance model. A caller-supplied `JournalAnchor` is only a test input, not a trusted external authority.

The prototype also does not prove that a transport send is ordered after a durable attempt marker. The production coordinator must remain fail-closed for ambiguous multi-attempt histories until that ordering and recovery contract are independently established.

## Reproduction

```sh
pytest -q tests/test_outbox_attempt_journal_crash_recovery.py
```

No local test run or production/provider verification is claimed by this research change.
