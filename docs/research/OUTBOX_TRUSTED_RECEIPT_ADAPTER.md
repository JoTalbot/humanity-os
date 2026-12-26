# Trusted receiver receipt adapter: provenance boundary

Status: synthetic research prototype only. No provider, production database, credential,
or delivery endpoint is contacted. This work does not implement or approve T2 dispatch.

## Research question

R246 made the correct conservative change: two matching SHA-256 strings supplied in a
caller-constructed `LookupEvidence` object are assertions, not evidence that either value
came from the immutable persisted envelope or an authenticated receiver receipt.

This prototype tests the next architectural boundary: can reconciliation accept only
operation and receipt identifiers, load both records itself, derive the envelope digest
from persisted bytes, authenticate the complete receipt payload, and then classify the
result without accepting caller-supplied digest fields?

## Model

The disposable SQLite model contains:

- `operations`: operation ID, persisted idempotency key, exact scope fingerprint, and
  canonical envelope bytes;
- `receipts`: receipt ID, exact signed receipt body bytes, and authentication tag;
- UPDATE/DELETE triggers on both tables, making rows append-only through ordinary SQL
  statements in this prototype.

The adapter accepts only `operation_id` and `receipt_id`. It then:

1. Loads the operation and receipt from the store itself.
2. Verifies the receipt authentication tag over the exact body bytes.
3. Parses the body and requires canonical JSON plus the exact expected field set.
   This rejects duplicate-key/non-canonical encodings and unsigned/unknown metadata.
4. Binds receipt ID, operation ID, idempotency key, and scope fingerprint to the
   persisted operation row.
5. Computes SHA-256 over the exact persisted envelope bytes and compares it with the
   authenticated receipt claim.
6. Computes the receipt-body digest from the exact authenticated bytes.
7. Returns `delivered_reconciled` only for an authenticated, exact-identity, matching
   accepted receipt. A rejected or ambiguous receipt never becomes delivery success.

No caller can submit `expected_envelope_sha256` or `observed_receipt_sha256` to the
adapter API. A missing row, invalid signature, wrong identity, non-canonical payload,
or digest mismatch fails closed. None of these states permits replay.

## Results

The standalone probe passes its three built-in scenarios. The current focused regression
module contains **14 collected cases** after parameter expansion, covering:

- valid authenticated receipt and digest derived from persisted bytes;
- adapter API excludes caller-provided digest arguments;
- missing operation/receipt;
- invalid and non-ASCII provider authentication tags;
- a signed receipt with a non-string outcome;
- wrong operation ID, idempotency key, and scope;
- validly authenticated receipt claiming the wrong envelope digest;
- signed but non-canonical receipt body;
- UPDATE/DELETE rejection for operations and receipts;
- definitive rejection not being misreported as delivery success.

Initial local validation in the research session:
- `python benchmarks/probe_outbox_trusted_receipt_adapter.py`: PASS;
- `pytest -q tests/test_outbox_trusted_receipt_adapter.py`: 12 passed at that point.

Subsequent exact-head GitHub Actions run #51907526639 on the original PR head completed
all quality gates successfully. Its repository-wide pytest step reported **695 passed,
1 warning**, including this test module at its current 14-case parameter-expanded shape;
Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean
wheel/sdist smoke tests, and the WCAG 2.2 A/AA browser audit also passed.

The first fresh-main R258 reapplication passed exact-head CI run #51911164271 on
`59de73bbf200c34ca5a5000589098448356e2ef7`: the repository-wide suite reported
**705 passed, 1 warning**, and all quality gates passed. The current branch additionally
includes the subsequent main commit #7528625 (the independent npm lifecycle-guard test
update) and therefore requires its own exact-final-head CI run. The focused tests were
originally executed in an isolated temporary project-shaped directory because the
connector-backed session does not provide a checkout of the repository.

## Security interpretation and limits

### What this demonstrates

A digest comparison becomes meaningful only after the adapter independently establishes
the provenance of both byte sequences and binds the receipt to the exact persisted
operation identity. The public reconciliation interface should accept stable identifiers,
not caller-asserted hashes or booleans such as `scope_matches=true`.

The receipt signature must cover every field that affects reconciliation. RFC 9421
explains that unsigned message components remain modifiable and that signatures need
appropriate coverage and replay controls:
https://www.rfc-editor.org/rfc/rfc9421

Python's `hmac.compare_digest` is used for constant-time comparison of the fixture
authentication tags:
https://docs.python.org/3/library/hmac.html

SQLite triggers reject ordinary UPDATE/DELETE statements, but they are not a complete
tamper-proof storage boundary. A principal able to alter the schema, drop triggers,
replace the database file, or restore an old snapshot can bypass this model:
https://www.sqlite.org/lang_createtrigger.html

### What this does not demonstrate

- The HMAC key is a test fixture shared with the verifier. It is not a production
  provider-signature design. Production should verify the provider's documented
  signature or authenticated protocol using vetted algorithms, explicit key identity,
  rotation/revocation rules, and narrowly scoped key custody.
- The prototype does not prove that a real provider signs receipts, retains them, or
  returns them from an authenticated exact-scope lookup.
- The SQLite connection and trigger owner are trusted. This is not protection against
  a privileged database administrator, file replacement, schema tampering, rollback,
  or compromised process.
- Canonical JSON here is a local fixture encoding, not a universal provider digest
  standard. Production must version the canonicalization profile and bind all
  effect-bearing fields, including destination, operation type, tenant/account,
  schema version, and payload.
- The in-process Python adapter is not a sandbox against arbitrary code execution in
  the same interpreter. Its trust comes from the service boundary, key custody, and
  exclusive access to the trusted store, not from Python object secrecy.
- Receipt authenticity does not authorize a new send. The result is reconciliation of
  the original operation only; `may_replay_same_key` remains false.

## Production adapter acceptance gates

Before this pattern can be used in T2:

1. Define a versioned, provider-specific signed receipt contract and exact signature
   coverage; reject unknown critical fields and invalid key IDs.
2. Bind tenant, provider, provider account, region, endpoint, side-effect type,
   operation ID, idempotency key, and envelope digest to one immutable operation.
3. Load the immutable envelope and receipt through trusted repository/store methods;
   never accept caller-supplied hashes as proof.
4. Verify signature/authentication and anti-replay semantics, including receipt ID,
   nonce or unique event ID, timestamp/expiry, and key rotation policy.
5. Enforce append-only evidence in the real store and test migration, backup/restore,
   retention, and privileged mutation threat models.
6. Add real-store fault injection and provider sandbox tests for duplicate, conflicting,
   delayed, replayed, expired, and cross-scope receipts.
7. Obtain independent security review and explicit owner authorization for the exact
   provider/account/region/side-effect scope.

T2 production Outbox acceptance remains **BLOCKED**. This research artifact changes no
production Outbox/store/schema/API/worker/provider/delivery/workflow/runtime behavior,
does not use credentials, and does not send or replay requests.
