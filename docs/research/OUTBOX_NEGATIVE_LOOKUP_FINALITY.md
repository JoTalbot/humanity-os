# Receiver negative-lookup finality and safe retry boundary

Status: synthetic research/prototype only. No provider, production store, credential, or delivery endpoint is contacted.

## Question

When does an authenticated receiver response of `not_found` prove that an ambiguous request did not create a remote effect, rather than merely showing that the lookup path has not observed it yet? Separately, what evidence is sufficient to reconcile a positive receipt as the original immutable operation?

A negative lookup is safe evidence only when delayed writes and stale reads are bounded and the receipt cannot already have expired. A positive receipt requires stronger provenance than caller-supplied digest equality.

## Conservative negative-lookup proof

Represent elapsed time since the **earliest possible first transmission** as a closed interval `[age_lower, age_upper]`. Never reset the origin on retry, worker restart, lease renewal, or lookup.

For a bounded-staleness lookup, define:

- `D_commit`: maximum time from request transmission to any possible receiver commit;
- `L_replica`: maximum lag before the lookup view reflects a committed receipt;
- `U_clock`: justified clock uncertainty;
- `M_safety`: additional operational margin;
- `T_receipt_min`: guaranteed minimum period for which an accepted receipt remains lookup-visible.

The conservative finality horizon is:

`H_final = D_commit + L_replica + U_clock + M_safety`

A negative lookup can prove non-acceptance only when authentication and exact provider/account/region/endpoint/side-effect scope are established, consistency is documented, and both conditions hold:

1. `age_lower >= H_final`: every request that could still commit, and every committed receipt that could still be hidden by bounded lag, must now be observable.
2. `age_upper < T_receipt_min`: an accepted receipt cannot already have expired and disappeared from lookup.

Only `proven_not_applied` permits retry with the **same persisted idempotency key**. It never permits minting a new key.

## Positive receipt provenance: prototype boundary

The previous model accepted two caller-controlled strings, `expected_envelope_sha256` and `observed_receipt_sha256`. An attacker could supply the same arbitrary 64-character value twice and obtain `delivered_reconciled`. Hash syntax and equality do not establish where either value came from.

The prototype replaces those fields with a signed `ReceiptAttestation` containing:

- the persisted idempotency key;
- a fingerprint of the complete provider/account/region/endpoint/side-effect scope;
- SHA-256 of the immutable envelope loaded from durable storage before first send;
- SHA-256 independently derived from the authenticated receipt payload;
- the provider receipt identifier;
- an HMAC-SHA-256 signature over all five claims.

The policy classifier requires a verifier configured with a key of at least 256 bits, verifies the signature using constant-time comparison, and checks that the attested operation key and scope match the persisted operation and lookup context. Missing verifier, missing attestation, malformed claims, invalid signature, or identity mismatch returns `receipt_unverified`. A valid attestation with different envelope/receipt digests returns `receipt_payload_mismatch`. Only a valid signature, exact identity binding, and matching digests yields `delivered_reconciled`.

### Trust boundary and limitations

This is a protocol sketch, not a production security boundary:

1. The signing key must be generated, stored, rotated, and accessed only by a trusted adapter/service identity. It must never be supplied by the API caller or stored in an untrusted database field.
2. Only the adapter may create attestations, and it must load the original envelope from durable storage and independently authenticate and scope-check the provider receipt before signing.
3. The verifier key must be injected by trusted application wiring. Letting an untrusted caller choose both the attestation and verifier key defeats the design.
4. The HMAC binds claims but does not itself prove that adapter code behaved correctly. Production assurance requires adapter isolation, key custody, audit logging, and fault-injected tests against the actual persistence and provider boundary.
5. Canonicalization must be versioned and deterministic. The scope fingerprint must cover provider, account/tenant, region, endpoint, and side-effect namespace. The signed message format must be versioned before interoperability or key rotation is implemented.
6. HMAC is a symmetric trust model. If independent services must verify without gaining signing authority, use an asymmetric signature scheme and an explicit key-rotation/revocation policy instead.

The prototype deliberately does not add a production Outbox adapter, key store, database schema, worker, or provider integration. The verifier's constructor is exposed for deterministic tests; production wiring must keep the verification key and attestation signer inside the trusted service boundary.

## Evidence ordering and decisions

Authentication and exact scope are prerequisites for interpreting lookup results. Then classify positive evidence before consulting negative-lookup consistency metadata:

- `exact_receipt`: require a valid adapter attestation, exact persisted key/scope binding, and matching immutable-envelope/receipt digests. Otherwise return `receipt_unverified` or `receipt_payload_mismatch`, require manual reconciliation, and never replay. Positive reconciliation does not depend on negative-lookup consistency or receipt-retention metadata.
- `conflicting_receipt`: return `receipt_conflict`; manual reconciliation required.
- `unavailable`: return `lookup_unavailable`; never replay.
- `not_found`: require recognized consistency, bounded timing, and guaranteed minimum receipt retention.

| Evidence | Result | Replay same key |
|---|---|---|
| Valid signed exact-scope attestation; matching immutable-envelope and receipt digests | `delivered_reconciled` | No |
| Missing verifier/attestation, forged signature, malformed claims, or wrong key/scope | `receipt_unverified` | No |
| Valid signed attestation with different envelope and receipt digests | `receipt_payload_mismatch` | No |
| Conflicting receipt in authenticated exact scope | `receipt_conflict` | No |
| Lookup unavailable | `lookup_unavailable` | No |
| Negative lookup, consistency unknown | `negative_not_authoritative` | No |
| Negative lookup before finality horizon | `negative_not_final` | No |
| Negative lookup at/after possible receipt expiry | `negative_after_retention` | No |
| Missing minimum receipt retention | `receipt_retention_unknown` | No |
| Negative lookup after finality but before guaranteed expiry | `proven_not_applied` | Yes, same key only |

## Adversarial acceptance scenarios

The focused suite covers negative finality/retention boundaries, unknown consistency, unavailable/conflicting outcomes, valid signed receipt, arbitrary matching caller-supplied digest claims with an invalid signature, wrong operation key, wrong scope, altered payload digest, missing verifier/attestation, malformed receipt identity, and too-short verifier keys.

## Production acceptance remains blocked

- No production Outbox implementation or adapter exists in this research change.
- No real store read, provider authentication, receipt verification, HMAC key custody, key rotation, or delivery was exercised.
- Provider commit/replication/retention bounds still require provider-specific evidence.
- Production acceptance requires durable-store and adapter fault-injection tests, receiver commit-crash recovery, replay suppression, authenticated sandbox receipts, and operational key-management review.
- This research does not authorize retry, replay, external delivery, or release. T2 production Outbox acceptance remains **BLOCKED**.


## Cryptographic references

- [RFC 2104, HMAC: Keyed-Hashing for Message Authentication](https://datatracker.ietf.org/doc/html/rfc2104), especially Section 3: keys should be random; keys shorter than the hash output length are strongly discouraged; periodic key refresh is a fundamental security practice.
- [NIST FIPS PUB 198-1, The Keyed-Hash Message Authentication Code (HMAC)](https://nvlpubs.nist.gov/nistpubs/fips/nist.fips.198-1.pdf), Sections 2.3 and 3: defines the shared secret key and requires an appropriate security strength. The prototype's 32-byte minimum for HMAC-SHA-256 is a conservative design choice aligned with its 256-bit output, not a claim that the RFC mandates this exact key size.
