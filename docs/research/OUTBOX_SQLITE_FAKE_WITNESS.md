# SQLite fake witness — process-restart and request-ledger prototype

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research-only local fixture. It is not an independent anti-rollback authority.

## Purpose

The in-memory witness exercises CAS logic but loses its state on process restart. This prototype adds a SQLite-backed fake to test atomic persistence of the high-water tuple and immutable request-result rows, restart recovery, delayed retries, and competing writers.

## Transaction contract

advance(operation_id, expected, next_value, request_id, payload_digest) runs one BEGIN IMMEDIATE transaction:

1. Resolve a previously committed request ID before comparing the current tuple. A delayed retry of request R1 must return R1's original result even after R2 has advanced the high-water tuple.
2. Reject reuse of a known request ID with a different canonical digest.
3. For a new request, compare the exact expected tuple.
4. Persist the next tuple, increment the retained request count, and insert the immutable request-result row in the same transaction.
5. Commit both state and result or neither.

The database installs SQLite triggers that reject ordinary UPDATE and DELETE statements against request-result rows. This is an accidental-mutation guard, not a security boundary against an administrator who can alter the schema. Each immutable row retains the stable request ID and payload digest needed to recompute its request digest on reopen; the canonical digest binds both operation ID and request ID as well as the transition tuples and payload digest. Renaming a retained request ID while preserving row count, sequence, tuple chain, and final-state metadata is therefore detected. The fixture checks the retained row count, walks every request-result row in insertion order, verifies that each previous tuple equals the preceding result, validates each one-step successor, recomputes every request digest, and checks that the final row matches the current high-water tuple and last-request metadata. Delayed replay also compares the stored previous/current tuples with the caller's expected/next tuples before returning success. A missing or discontinuous historical row is an integrity failure, not an unknown/new request.

## Tuple input validation

The advance boundary validates both expected and successor tuples before computing a request digest or opening a transaction. Epoch, generation, and attempt counters must be exact non-negative integers (`bool` is rejected even though Python treats it as an `int` subclass); incarnation and chain-head fields must be strings with the genesis/non-genesis shape enforced. This prevents Python equality/arithmetic from accepting boolean counters as valid CAS generations. Malformed persisted tuple JSON is rejected by the same validator during ledger recovery.

## API identity validation

The write API rejects non-string or empty `operation_id` and `incarnation_id` values in `create_operation()`, and non-string or empty `operation_id`, `request_id`, and `payload_digest` values in `advance()`, before opening a transaction. This is necessary because SQLite TEXT affinity accepts BLOB values; allowing them through the API could commit a database that only fails on the next reopen. Parameterized regressions cover all five inputs, assert no state/request row is written, and reopen the same database successfully.

## On-disk schema compatibility

The prototype currently requires the request-ledger schema that stores `payload_digest`. Opening an earlier experimental database that lacks this column fails closed with `witness_schema_incompatible`; the fixture does not silently infer or backfill historical payload digests because doing so would weaken the recomputation check. This is an explicit research-fixture compatibility boundary, not a production migration strategy. Discard/recreate only disposable experimental databases, or design and review a separately versioned migration before retaining data. Startup also verifies the uniqueness structure, not just column names: operation IDs must be unique, request IDs must be unique within an operation, and sequence numbers must be unique within an operation. This prevents an on-disk table with the expected columns but missing primary/unique constraints from being accepted as a valid CAS ledger. The checks inspect declared, non-partial SQLite unique keys; they do not treat the local database as tamper-proof or independently durable.

## Tests

- Restart and delayed R1 retry after R2: return the original R1 result without changing the current tuple.
- Request-ID equivocation: reject and preserve state.
- Distinct stale successor: reject a stale expected tuple.
- Two independent SQLite connections racing: exactly one successor commits.
- Ordinary SQL UPDATE/DELETE against request-result rows is rejected by immutability triggers.
- Historical result-row deletion after explicitly dropping the trigger (administrator-level bypass) is detected by the retained-count check on reopen.
- Historical request-digest tampering with the final state and row count preserved is detected by recomputing the digest on reopen.
- Rewriting the retained request ID and matching `last_request_id` while preserving row count and tuple chain is detected because request identity is part of the recomputed digest.
- Rewriting a non-final result row after dropping the update trigger, while preserving row count and the final row, is detected by the full-chain continuity check on reopen.
- Orphan request-result rows without a matching operation state fail closed on reopen, even if inserted by a connection with foreign-key enforcement disabled.
- Rejected transition: no state or request-result row is committed.
- Non-text/bytes write inputs for operation, incarnation, request, and payload identities are rejected before transaction entry; the ledger remains unchanged and can be reopened.

- Two independent SQLite connections concurrently submitting the same stable request ID and identical transition: exactly one commits, the other returns the identical stored result as a replay, and only one ledger row remains.

## Limits

SQLite process-restart persistence is not independent durability. If the witness and journal share a filesystem, administrator, backup vault, restore workflow, or encryption-key domain, a coordinated stale restore can roll both back consistently. The triggers reject ordinary row mutation but can be removed by an administrator with DDL access; the regression explicitly drops the delete trigger to model that bypass, after which the retained-count check detects the missing row. The chain and digest checks detect isolated historical tuple or digest rewrites, but they do not cryptographically authenticate the entire history against an administrator who can coherently rewrite multiple rows and related state. The request digest is an unkeyed consistency checksum, not an authenticity proof. Nor does it detect whole-database rollback. WAL and synchronous=FULL are a test configuration, not proof of storage-controller or power-loss behavior.

The fixture does not implement authority promotion, signature verification, cloud IAM, multi-host deployment, provider reconciliation, or exactly-once delivery. Do not wire it to production dispatch. A real witness still needs a separate administrative/backup failure domain, strongly consistent recovery reads, a promotion root outside both restore domains, and isolated restore drills.


## Genesis-state recovery validation

Startup validates the operation identity and the genesis tuple for every retained state row before branching on whether request rows exist. An empty ledger is not exempt from tuple validation: an empty incarnation ID or operation ID fails closed on reopen rather than being returned as a malformed initial state. This is a local integrity check, not protection against an administrator able to rewrite the database coherently.


## Persisted request identity types

SQLite affinity does not enforce the declared TEXT type: a privileged writer can store BLOB values in request identity columns. Recovery therefore validates that each retained `request_id`, `request_digest`, and `payload_digest` is a non-empty string before recomputing its digest. Reopen regressions inject BLOB values into each of the three fields independently. A non-text value fails closed as `witness_request_identity_invalid`; it is not allowed to leak into replay lookup or canonicalization as an unclassified exception. This is corruption detection, not protection against a privileged administrator coherently rewriting the complete database.


## Malformed retained result during a live retry

Startup verifies the complete retained ledger, but an out-of-band privileged writer can still alter a row after a witness connection has opened. A delayed retry now parses the stored previous/current tuples inside a guarded integrity boundary: malformed JSON or tuple data becomes the typed `witness_replayed_result_malformed` failure. All failed CAS/replay paths roll back an active transaction before propagating the error, so the connection is not left holding a write lock. A regression mutates a retained result through a second SQLite connection after startup and verifies both fail-closed behavior and transaction cleanup.

This is defense against accidental or concurrent out-of-band corruption in the local fixture, not a security boundary against a privileged database administrator.

## Malformed live state during a read

Startup verifies each retained state tuple, but a second connection or
out-of-band writer can corrupt a state row after the witness has opened.
`read()` now applies the same tuple invariants at the read boundary and maps
malformed persisted values to the typed
`WitnessIntegrityError("witness_state_tuple_invalid")` result rather than
returning an invalid tuple to its caller. A regression mutates the epoch to a
negative value through a second SQLite connection after startup and verifies
that the live read fails closed.

This is local corruption detection, not protection against an administrator
who can rewrite the database coherently or restore an older complete snapshot.
