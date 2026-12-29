# Durable fake receiver — Outbox crash-window research

Decision: implement

## Purpose and boundary

This fixture closes one narrow gap in the Issue #3039 research matrix: the
receiver-side idempotency ledger now survives closing and reopening a process
connection. It is deliberately a local SQLite fake, not a real provider,
independent failure domain, distributed receiver, or production adapter.

## Contract exercised

- The deduplication identity is the pair (scope, idempotency key).
- A canonical JSON request digest is stored with the synthetic effect.
- Canonicalization accepts only JSON-compatible values, requires string object
  keys at every nesting level, rejects non-finite numbers, and sorts keys.
  This prevents Python JSON's permissive coercions (for example, integer keys
  becoming strings) from collapsing distinct in-memory requests to one digest.
- The effect row and deduplication result are one SQLite transaction.
- An identical retry returns the original effect ID.
- Reusing a key with a changed request fails closed.
- Different scopes are isolated.
- Multiple independent SQLite connections racing on one key converge on one row.
- Independent processes racing on one key converge on one row.
- An abrupt receiver-process exit immediately after transaction commit, before the caller can observe the acknowledgement, is recovered by reopening and replaying the same key.
- Scope and idempotency-key inputs must be non-empty ASCII text without embedded NUL; invalid identities fail before a transaction/write.
- The fixture uses WAL and synchronous=FULL; this is a test profile, not a
  certification of power-loss durability or any deployment filesystem.

## Failure window exercised

The restart regressions cover both connection disposal and abrupt process exit
after the receiver commit but before acknowledgement observation. A fresh
process reopens the database and retries with the same key; the original effect
ID is returned and the durable effect count remains one. A separate eight-process
race checks that independent SQLite connections converge on one effect. These
are local process/storage tests, not network delivery or independent failure
domain evidence.

## Reproduction

`pytest -q tests/test_outbox_fake_receiver.py`

## Limits / next acceptance work

This fixture does not yet orchestrate the complete local-journal + external
anchor + receiver protocol, kill worker processes at every boundary, inject
disk/VFS failures, model receiver retention expiry, or validate backup/restore
under concurrent WAL activity. It does not prove the anchor is independent:
both the journal and fake receiver are local SQLite files. No production
dispatch, retry, API, schema, or provider capability is changed. Issue #3039
must remain open, and unknown outcomes must remain quarantined unless a
provider-specific contract supplies stronger evidence.
