# Quota event-chain integrity and external anchors

## Research question

Can a local append-only event history detect edits, deletion, reordering, or
rollback when the SQLite authority and its event rows share one trust domain?

## Prototype

`research_prototypes/quota_event_chain.py` builds a deterministic SHA-256
hash chain over canonical quota event payloads. Every record commits to the
previous digest, and verification checks contiguous sequence numbers, link
continuity, payload digest, and an independently retained sequence/digest
checkpoint. The implementation uses only the Python standard library.

## Findings

- A hash chain detects accidental or malicious edits to any event when checked
  against an independently retained digest at or beyond the modified sequence.
- A separately stored anchor also detects rollback below its recorded sequence.
- A chain without an independent anchor is not an integrity boundary: a writer
  able to rewrite the database can regenerate every digest.
- An anchor is a freshness checkpoint, not a complete distributed commit
  protocol. The anchor must be advanced durably and monotonically; if SQLite
  commits an event but the external anchor update is lost, recovery needs an
  explicit reconciliation policy.
- Anchoring only the latest digest detects rollback and rewrites before that
  point, but does not authenticate the newest suffix until a later anchor is
  durably published.
- SHA-256 chaining provides tamper evidence, not confidentiality, authorization,
  availability, or multi-host consensus. An HMAC adds key-based authenticity
  only while its key remains outside the database trust domain; it still does
  not solve freshness or cross-system atomicity by itself.

## Test matrix

The focused tests cover normal verification, intermediate and terminal
anchors, payload edits, deletion, reordering, link substitution, full-chain
rewrite, rollback below a trusted checkpoint, sequence gaps, and malformed
amounts. These are deterministic unit tests, not a process-crash or storage
hardware durability test.

## Benchmark harness

`research_prototypes/benchmark_quota_event_chain.py` measures chain creation
and verification throughput plus traced Python allocations. It accepts explicit
event counts and repeat counts, emits machine-readable JSON, and verifies the
terminal digest after each measurement. Run it from the repository root:

```bash
python research_prototypes/benchmark_quota_event_chain.py --sizes 1000 10000 100000 --repeats 3
```

A connector-side smoke run on CPython 3.13.5 (100, 1,000, and 5,000 events;
two repeats; best elapsed time) measured approximately 26–28k events/s for
both building and verification. Builder peak traced allocations grew from
about 50 KiB at 100 events to 2.6 MiB at 5,000 events because it returns and
retains the full record list. Verification's measured incremental traced
allocations stayed near 2 KiB because the benchmark starts tracing after the
records are built and passes an iterator; this excludes the caller-owned input
list and is not total process RSS. These are smoke measurements, not portable
performance claims or production capacity targets.

The asymmetry is intentional: chain construction materializes output, while
verification can consume an iterable in one pass with constant auxiliary
working memory. A production paginated verifier should preserve that streaming
property and enforce page/record-size limits at its input boundary.

## Decision boundary

Keep this as a research-only companion to the quota authority event-replay
prototype. Do not claim that a local hash chain alone protects a database from
a privileged writer. A production design must choose an independently protected
monotonic anchor service and specify the crash/reconciliation protocol for the
SQLite-commit/external-anchor gap before relying on the chain for admission or
recovery.
