# Reasoning comparison snapshot consistency research

**Status:** executable real-schema research prototype; no production adapter or runtime change.  
**Owner:** Agent 5.  
**Branch:** agent-5/research-comparison-snapshot.

## Research question

Can sequential alternatives in a Reasoning Engine comparison observe different committed evidence-assessment states when each alternative opens independent SQLite reads, and does one caller-owned read transaction keep every alternative on the same snapshot?

This isolates a requirement stronger than "each individual run is internally consistent": all roots and alternatives in one comparison must share one database snapshot.

## Run

~~~
python benchmarks/prototype_reasoning_comparison_snapshot.py
~~~

The script creates a temporary WAL database, initializes the real application, and uses normal local API writer paths to create one source-backed knowledge record, two alternative root claims referencing that record, and an initial evidence assessment. It then adds a second assessment between the two alternative reads.

For each alternative, the read fixture checks that its root claim is present and counts the evidence-assessment rows for the shared knowledge record, scoped to the owner workspace.

## Expected result

~~~
PASS: independent comparison reads can mix evidence-assessment snapshots
independent alternatives: (1, 1) -> (1, 2)
shared-snapshot alternatives: (1, 1) -> (1, 1)
fresh reader after writer commit: (1, 2)
~~~

The first tuple component is the root-claim row count; the second is the evidence-assessment count.

- Independent read sessions expose the first alternative to one assessment and the second to two. The combined comparison therefore contains observations from different committed states.
- A single explicit read transaction keeps both alternatives at one assessment even after the writer commits the second.
- A fresh reader after the shared transaction closes sees both committed assessments.

## What this establishes

If the standalone fixture passes, it demonstrates on the actual HUMANITY OS tables and normal API writer path that a comparison-wide snapshot is observably different from a per-alternative snapshot. It provides a deterministic acceptance test for future session propagation through ReasoningEngine.compare().

This does **not** execute the production ReasoningEngine.compare() implementation, prove result parity, or show that a shared-session adapter is already present.

## Limits and production gates

- The fixture observes root existence and evidence-assessment row counts; it does not reconstruct the full reasoning result, graph traversal, latest-assessment selection, source lineage, or claim coverage output.
- Both roots share one knowledge record to make the concurrent assessment update visible to each alternative. This is a controlled interleaving, not a representative workload distribution.
- The reader is owner-workspace scoped. This does not prove private-authorship or multi-workspace ACL parity.
- No throughput, contention, storage-growth, or production latency claim is made.
- The standalone script must be executed directly; the standard repository CI quality workflow does not imply that this research script ran.

Before production adoption, require differential tests for all output fields and ordering, workspace/principal visibility, both relation endpoints, latest assessment semantics, lineage and independence, root validation, all alternatives sharing one transaction, and cleanup on success/exception/cancellation/timeout. Keep provider/network waits and writes outside the read transaction; bound its lifetime and measure WAL/checkpoint effects using the separate WAL lifecycle research.

Related research: PRs #651/#658 (synthetic read-session consistency), #661 (WAL reader lifetime), #670 (real-schema single-session lifecycle), and #632 (bounded graph batch reads).

## Safety

- Research benchmark and documentation only; no production runtime, schema, API, authorization, graph limits, or WAL settings changed.
- No other agent branches or main modified.
- No merge, deployment, release, or external data access.
