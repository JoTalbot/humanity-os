# Outbox per-attempt evidence provenance: research boundary

Decision: close — retain as a design gate; do not implement in the production
Outbox until the storage and adapter trust boundaries are specified.

Status: synthetic research prototype only. No provider, production store,
credential, or delivery endpoint is contacted.

## Why this follow-up exists

The per-attempt finality model requires immutable timing bounds for every
transmission. Its arithmetic is safe only if the bounds and attempt identity
cannot be silently replaced, reordered, omitted, or borrowed from another
operation or provider scope. The closed research prototype demonstrates the
timing counterexample but assumes those provenance properties.

This investigation separates two questions:

1. **Evidence integrity:** can a consumer detect altered, reordered, missing,
   or cross-scope attempt snapshots?
2. **Evidence durability:** can the system prove that the snapshot was
   committed to durable storage before the network transmission began?

The prototype addresses only the first question.

## Synthetic evidence envelope

Each attempt snapshot binds:

- operation identifier and persisted idempotency key;
- exact scope fingerprint;
- monotonically increasing attempt index;
- capability revision and immutable commit/replica/clock/margin bounds;
- digest of the preceding attempt record;
- an HMAC authenticator over a canonical representation.

The verifier requires a complete sequence beginning at zero, stable
operation/key/scope identity, valid non-negative integer bounds, a continuous
digest chain, and a valid authenticator for every record. It fails closed on
missing evidence, sequence gaps, reordering, tampering, cross-scope reuse, or
an unavailable verification key.

Run the prototype and focused tests:

```bash
python research_prototypes/outbox_attempt_evidence.py
pytest -q tests/test_outbox_attempt_evidence.py
```

## What this does not prove

- HMAC proves integrity only relative to a secret held by a trusted signer;
  it does not establish that the signer observed a real transmission or
  truthful provider capability.
- A valid chain does not prove that records were durably committed before
  send, nor that a crash cannot occur between persistence and transmission.
- A hash chain detects internal deletion/reordering only when the verifier
  has an independently trusted chain head or expected record count. A caller
  that supplies a truncated prefix cannot prove that later records never
  existed.
- A process-local signing key, caller-constructed records, or an untrusted
  scope fingerprint is not an acceptable production trust boundary.
- Wall-clock age derivation, monotonic-clock restart behavior, and bounded
  clock uncertainty are intentionally outside this prototype.

## Required production design gates

Before implementation, specify and independently review:

1. **Write-before-send transaction:** persist the attempt intent and immutable
   bounds before invoking the transport; define crash behavior between commit
   acknowledgement and actual send.
2. **Trusted adapter provenance:** the adapter, not arbitrary callers, derives
   the provider/account/region/endpoint/side-effect scope and binds the
   idempotency key to the durable operation.
3. **Durable completeness:** store an authoritative attempt count or chain
   head in the same transaction domain, so a truncated history is detectable.
4. **Key lifecycle:** define signer identity, key rotation, verification-key
   retention, compromise response, and replay protection.
5. **Clock model:** define the persisted timestamp source and uncertainty
   interval across process restarts and hosts; never treat a process-local
   monotonic timestamp as portable.
6. **Recovery semantics:** fault-inject crashes before persistence, after
   persistence but before send, during send, and after remote acceptance but
   before local acknowledgement.
7. **Provider contract evidence:** independently establish per-revision commit,
   replication, and receipt-retention bounds for the exact operation scope.

## Decision

Keep this as a research-only integrity probe. Do not infer production
readiness from a passing unit test or HMAC check. The earlier per-attempt
timing model remains necessary for heterogeneous capability bounds, while
this prototype is only a partial prerequisite for trustworthy inputs. No
production runtime, schema, API, worker, retry policy, or delivery behavior
changes.
