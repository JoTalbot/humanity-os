# External freshness receipt verifier — research prototype

Status: isolated research prototype; not wired into Outbox dispatch or a provider adapter.

Decision: close

The narrow research question is closed at the unit-model level: signature verification must be followed by exact semantic binding to caller intent, including the trusted signing-key ID. This does not close the broader external-authority or delivery questions listed below.

## Question

Does a signed root receipt prove the exact authorization that a caller intends to use, rather than merely proving that some key signed some bytes?

## Prototype boundary

`research_prototypes/outbox_external_freshness_receipt.py` verifies an Ed25519 signature over a fixed, versioned receipt field set and then compares the signed claims with caller-supplied expectations:

- root identity, a minimum independently supplied root epoch, and a minimum independently supplied root commit sequence;
- authority identity and epoch;
- complete scope digest;
- stable request ID and request digest;
- exact predecessor and successor tuples;
- committed result code and positive root commit sequence;
- signing-key ID against the caller's trusted key selection.

Malformed digest shapes, booleans masquerading as integers, invalid signature encoding, unknown protocol versions, wrong signing keys, and mismatched claims fail closed. The receipt's signature covers the commit sequence and signing-key identifier. The caller must supply an independently sourced minimum commit sequence when it needs to reject an older signed transition within the same root epoch; the verifier does not infer “latest” from a positive sequence alone.

The verifier also validates the caller's expected-binding object before comparing claims: identity/key identifiers must be non-empty ASCII strings, digests must be lowercase SHA-256 hex, epochs and the minimum commit sequence must be exact non-negative integers (not booleans), and predecessor/successor tuples must have exact non-negative integer components and a valid digest. Malformed expected inputs fail with typed verification errors instead of leaking Python type/comparison exceptions.

## Important limitations

- The minimum root epoch and minimum commit sequence must come from trust anchors outside the candidate restore domain. They are caller-supplied freshness floors, not values inferred from the candidate receipt. If either trust anchor is restored together with the receipt, this verifier cannot detect rollback.
- This prototype does not authenticate key distribution or key rotation; the caller must resolve the expected signing-key ID to the correct Ed25519 public key from a trusted registry.
- It does not implement RFC 8785 JSON Canonicalization Scheme. The signed payload is a constrained Python JSON representation with fixed string/integer/list fields. A cross-language wire contract still needs published canonical byte vectors.
- It does not prove the root is linearizable, independently administered, or durably backed up.
- It does not validate the receiver's idempotency behavior and does not prove provider delivery or exactly-once effects.
- The test signer is local fixture code; no private key management or production authority exists.

## Result

The tests distinguish signature validity from semantic binding: a correctly signed receipt for the wrong root, scope, request, authority epoch, tuple, or signing-key ID is rejected. Malformed caller expectations, boolean epochs/sequences, stale commit sequences, malformed tuples/digests, non-receipt objects, malformed signatures, and non-Ed25519 public-key objects are also rejected deterministically. Signature validity alone is insufficient. This is a unit-level property only, not a distributed-system guarantee.

## Signature wire-encoding boundary

The verifier requires the Ed25519 signature's padded Base64 representation to be exactly 88 characters before decoding, avoiding unbounded allocation for oversized attacker-controlled strings. After decoding, it re-encodes the 64-byte value and requires byte-for-byte equality with the supplied text. This rejects noncanonical Base64 pad-bit variants that decode to the same signature bytes, keeping the wire representation unique. Focused regressions cover both oversized input and a noncanonical final sextet.

## Cross-runtime integer boundary

The verifier now rejects integer claims and caller-supplied freshness floors above JavaScript's maximum safe integer (2^53 - 1), including root/authority epochs, root commit sequence, and both counters in predecessor/successor tuples. The same bound applies to expected bindings before comparison. Python's arbitrary-precision integers would otherwise accept values that a JavaScript JSON consumer cannot represent exactly; a rounded value could change the signed meaning across runtimes. Booleans remain rejected as integers.

This is a conservative interoperability guard, not proof of cross-language canonicalization. The maximum safe value remains accepted; 2^53 is rejected. Frozen byte/signature vectors and independent implementations in every supported runtime are still required before a production wire contract can be accepted.


## Frozen v1 Python reference vector

A deterministic regression now freezes one representative v1 receipt's exact signing bytes and Ed25519 signature. Its test-only private seed is `00 01 ... 1f`; it is not a production key. The vector detects accidental changes to field names, ordering, separators, array representation, integer formatting, ASCII encoding, or signature input. It is a Python implementation regression vector only: it does not establish RFC 8785/JCS conformance or cross-language interoperability. A production protocol still requires the same published byte vector to pass independently implemented encoders/verifiers in every supported runtime, plus a separately specified canonicalization contract.


## Bounded identifier wire fields

Receipt and expected-binding identifiers are limited to 1–128 visible ASCII characters (`0x21`–`0x7e`). This rejects control characters, whitespace-only values, empty strings, and oversized identifiers before signature serialization or binding comparison. Digests remain separately constrained to lowercase 64-character SHA-256 hex. This is a bounded-input hardening measure for the research verifier, not a complete transport/parser resource limit: callers must still cap the encoded receipt size before constructing the dataclass.
