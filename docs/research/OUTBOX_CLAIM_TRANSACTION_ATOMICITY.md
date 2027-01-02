# Outbox claim identity: transaction atomicity under concurrent delivery

Status: synthetic SQLite research prototype, not a production adapter.

## Research question

R258 defines the logical immutable-event identity rule. This follow-up tests the next gap: concurrent workers must not both observe an unseen event/attempt and accept competing claims.

## Model

The probe persists a canonical UTF-8 envelope fingerprint in SQLite. It rejects noncanonical SHA-256 payload digests and non-UTF-8-encodable strings (including escaped lone Unicode surrogates) before fingerprinting or database lookup, so malformed evidence cannot crash the write path or reserve an identity. It uses a primary key on event ID, a unique constraint on attempt ID, a unique attempt row, and `BEGIN IMMEDIATE` around the lookup/decision/insert sequence. Authorization denial occurs before reservation. Exact redelivery is classified by stored fingerprint; changed content under the same event ID is equivocation; a new event ID cannot bind an existing attempt.

## Concurrency regressions

- 16 concurrent exact deliveries: one accepted, fifteen idempotent.
- 12 concurrent fingerprints reusing one event ID: one accepted, eleven equivocation.
- 10 distinct event IDs competing for one attempt ID: one accepted, nine attempt-already-bound.
- Denied first delivery does not reserve identity.
- Independent connection reopen preserves event and attempt bindings.
- Uppercase, non-hex, short, long, and arbitrary payload digest strings fail closed without writes.
- Lone-surrogate values in each envelope string field fail before fingerprinting or database lookup, with no ledger mutation.

Run: `pytest -q tests/test_outbox_claim_transaction_atomicity.py` and `python benchmarks/probe_outbox_claim_transaction_atomicity.py --database /tmp/claims.sqlite`.

## Limits

SQLite's writer serialization and unique constraints are not proof for another database engine or production deployment. Production must choose correct isolation/locking, retry serialization conflicts without weakening identity checks, and acknowledge broker delivery only after commit. This does not test process/power failure, filesystem faults, broker guarantees, provider idempotency, or production migrations. No production Outbox/store/schema/API/worker/provider/delivery/workflow/runtime/credential/deployment/release changes. T2 production Outbox acceptance remains BLOCKED.
