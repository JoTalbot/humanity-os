# Quota event semantic audit (research prototype)

## Problem

A valid hash chain proves that event payloads are linked and that their bytes
match the recorded digests. It does not prove that those payloads describe a
valid quota-reservation lifecycle. An authorized or buggy writer can append a
perfectly hashed but impossible transition, mutate a reservation's identity
fields while producing a new valid chain, or reuse one idempotency key for
different reservations.

## Prototype

`research_prototypes/quota_event_semantics.py` provides a pure audit over the
six fields committed by the event-chain prototype:

- contiguous, one-based event sequence;
- non-empty reservation ID, idempotency key, and scope;
- positive exact-integer amount (booleans are rejected);
- immutable idempotency key, scope, and amount for each reservation;
- globally unique idempotency-key ownership across reservation IDs;
- lifecycle transitions `held → committed → release_pending → released`;
- no transition after terminal `released`.

The function returns event/reservation counts and sorted final states. It does
not write data, make admission decisions, authorize writers, or mutate runtime
quota behavior.

## Required verification composition

When both properties are required, the caller must:

1. verify the complete hash-chain envelope against the independently retained
   checkpoint, including the anchored-prefix proof and provisional suffix;
2. pass the exact payload projection that was hashed to the semantic audit;
3. reject the history if either verification stage fails.

Do not run the semantic audit on a separately reconstructed payload that omits
or normalizes fields differently from the hash verifier. The prototype rejects
unknown payload fields to make this boundary explicit.

## Complexity and checkpointing

The audit is single-pass in event order, but it is not constant-memory: it
retains one state tuple per reservation and one idempotency-key ownership entry.
Its time and memory costs are both O(number of reservations), with O(1)
additional work per event. A production paginated verifier must either replay
the complete history or persist an authenticated semantic checkpoint containing
the reservation states and idempotency ownership map. A checkpoint must be
bound to the same externally anchored event sequence and digest; an unbound
semantic snapshot can be rolled back or substituted independently.

A future benchmark should vary event count, active reservation cardinality,
lifecycle length, key cardinality, and page size. Measure peak RSS as well as
Python allocations; the audit's retained dictionaries dominate at high
reservation cardinality.

## Limits and acceptance gates

This is a research-only state-machine sketch. The transition graph must be
confirmed against the authoritative quota product contract before production
use. In particular, cancellation, expiry, partial release, retries, adjustments,
and administrative reconciliation may require additional states or event
types. The prototype does not authenticate event meaning, prove that a missing
external event was never omitted before append, protect against a compromised
anchor authority, or establish storage durability.

Before any production proposal, require a versioned event schema, an explicit
state-transition specification, property-based and mutation tests, replay from
genesis and from authenticated semantic checkpoints, and benchmarks at realistic
reservation cardinalities. Keep this code disconnected from runtime/admission
paths until those gates are satisfied.

## Anchored semantic checkpoint prototype

`research_prototypes/quota_semantic_checkpoint.py` explores a deterministic
snapshot format for a verified event prefix. It first runs the full semantic
audit, then stores one canonical row per reservation:
`[reservation_id, idempotency_key, scope, amount, state]`. Rows are sorted by
reservation ID, and the snapshot includes a schema version, event sequence,
chain digest, and SHA-256 digest of the canonical snapshot payload.

The important security boundary is that the external trust anchor must bind
**all three** values: event sequence, event-chain digest, and semantic
`state_digest`. Binding only the sequence and chain digest is insufficient:
an attacker could replace the reservation snapshot and recompute its unkeyed
state digest without changing the event-chain digest. The validator therefore
requires the externally retained `anchored_state_digest` and rejects a
snapshot unless it matches exactly.

Checkpoint creation now consumes the prefix as a one-pass iterable and keeps
only the latest semantic tuple per reservation; it does not first materialize
the complete event stream. Its retained working state is therefore O(unique
reservations), in addition to the final serialized checkpoint rows. This bounds
extra memory but does not reduce the O(events) replay time required to create a
checkpoint from genesis.

This is deliberately not a complete fast-recovery implementation. Creating a
checkpoint still requires replaying and auditing the full prefix. Validation
checks snapshot structure, uniqueness, canonical ordering, content digest, and
the externally anchored tuple; it does not authenticate the external anchor,
prove that the anchor was stored independently, or replay a suffix from the
restored state. The next prototype must add seeded suffix replay and prove
equivalence with genesis replay across arbitrary page boundaries and crash
points. A checkpoint whose three-part anchor is unavailable or mismatched must
never be used to enable quota admission.

## Seeded suffix replay prototype

The checkpoint prototype now includes `replay_semantic_suffix`. Given a
checkpoint whose sequence, chain digest, and state digest all match a trusted
external anchor, it applies a contiguous suffix against the restored
reservation map. It enforces the same lifecycle, immutable identity, amount,
and idempotency-key ownership rules as genesis audit, then emits a new
canonical checkpoint bound to the caller-supplied final chain digest.

The caller remains responsible for verifying the cryptographic suffix and
obtaining the final chain digest from that verifier. The helper deliberately
does not treat a supplied digest as proof. Empty suffixes preserve the original
chain digest; they cannot be used to advance or rewrite the anchor.

Suffix replay consumes the supplied page as a one-pass iterable. It peeks only
one event to distinguish an empty page (which must preserve the chain digest),
then applies the first event and remaining iterator directly; it does not retain
a second list proportional to page size. The restored reservation map remains
O(active reservations), while additional suffix-input memory is O(1).

Regression scenarios compare suffix replay with a full genesis checkpoint,
including a fixed-seed 48-event history spanning 12 reservations and all four
provisional lifecycle states. The same history is replayed with page sizes
1, 2, 3, 7, 16, and 47; each page checkpoint is JSON-serialized and restored
before the next page. Every result must equal genesis replay. A second
deterministic stress test uses five fixed seeds to generate interleaved
lifecycles with varying reservation cardinalities, then compares paged replay
at page sizes 1, 5, 11, 29, and the full event count against genesis replay.
This specifically exercises global sequence ordering while multiple independent
reservation state machines advance concurrently. A separate no-op replay test
confirms that an empty suffix preserves the checkpoint exactly.

These tests are reproducible generated examples, not a formal property-based
test suite, a performance benchmark, or a crash-consistency proof. The next
benchmark should measure genesis audit/checkpoint creation against restored
checkpoint plus suffix replay over event counts, active reservation
cardinalities, suffix fractions, and page sizes. Record median and tail latency,
Python allocation peaks using tracemalloc, and process peak RSS in fresh
subprocesses; report interpreter, platform, and seed. Do not infer production
performance from correctness-test timings. Follow-up work must also inject
interruption between page verification, semantic replay, and durable
checkpoint/anchor publication before considering a production design.

## Reproducible benchmark harness

`research_prototypes/benchmark_quota_semantic_checkpoint.py` compares full
genesis checkpoint construction with checkpoint restoration plus paged suffix
replay. It streams deterministic interleaved reservation histories rather
than pre-building the full input list, varies reservation cardinality and page
size, checks every paged result for exact checkpoint equality, and reports best
elapsed time, event throughput, and `tracemalloc` peak for both paths. The
memory measurement includes event generation and page buffers, but excludes
interpreter baseline and process RSS. The JSON output includes Python and
platform metadata. Example:

```sh
python research_prototypes/benchmark_quota_semantic_checkpoint.py \
  --reservations 1000 10000 --page-sizes 100 1000 --repeats 3
```

The harness deliberately uses deterministic placeholder chain digests: it
measures semantic checkpoint work only and does not verify event hashes. This
is explicit in the output and module documentation; production callers must
verify every page's cryptographic chain independently. The harness does not
claim process peak RSS, durable I/O cost, or crash consistency. Run in a fresh,
otherwise-idle environment and retain the full JSON output when comparing
revisions. Treat results as diagnostic, not as production SLO evidence.
