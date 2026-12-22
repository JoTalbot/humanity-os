# Compare-wide SQLite snapshot interleaving probe

Status: research-only synthetic fixture; not a ReasoningEngine integration test, production benchmark, or adoption decision.

## Question

Can two alternatives in a comparison observe different committed database generations when each alternative obtains its own SQLite connection, and does one query-only read transaction keep both alternatives on a single snapshot while a writer commits between them?

This isolates the Gate D compare-wide consistency requirement documented in the shared read-session design.

## Method

Run a disposable file-backed SQLite database in explicit WAL mode with two hypothesis rows, both initially at generation 1.

1. Independent control: read hypothesis A through one connection, commit generation 2 through a writer, then read hypothesis B through a fresh connection.
2. Shared-session case: open one connection, enable query_only, BEGIN, read A (pinning the snapshot), commit generation 3 through a writer, then read B through the same reader.
3. Attempt a write through the shared query-only reader and require SQLite to reject it.
4. After rolling back/closing the reader, open a fresh reader and verify it sees the writer's committed generation 3.
5. Count reader connection-factory calls in both comparison cases.

The probe intentionally performs the first SELECT before the writer commit. BEGIN alone does not pin a WAL snapshot.

## Executed result

Command: `python benchmarks/prototype_compare_snapshot_interleaving.py`

Result:

```text
PASS: independent alternatives split generations [1, 2]; one query-only shared snapshot observes [1, 1]; fresh reader observes committed writer state [3, 3]; connection opens 2 -> 1
```

This demonstrates the SQLite mechanism under a deterministic synthetic fixture: independently opened alternatives can split across generations, while alternatives sharing one read transaction observe the same pinned generation. The writer's commit remains visible to a fresh reader after the shared session ends.

## Interpretation and limits

- The result validates SQLite WAL snapshot behavior and the probe's assertions only.
- It does not exercise HUMANITY OS stores, authorization predicates, ReasoningEngine.run(), ReasoningEngine.compare(), persistence ordering, or the actual application connection factory.
- It does not establish latency improvement, throughput, writer SLO, capacity, or production safety.
- The fixture does not model rollback-journal mode, long-lived readers, checkpoint pressure, cancellation, or concurrent compare requests.
- A production Gate D implementation still needs one orchestration-owned session propagated through graph, knowledge, evidence-assessment, claim-assessment, and lineage reads, with all comparison alternatives sharing it. Append-only run/comparison writes must occur after the read session is rolled back and closed.
- Keep workspace/principal/private-knowledge SQL predicates unchanged. A shared session is a consistency boundary, never an authorization substitute.

## Next acceptance step

Add this interleaving shape to the real-schema integration tests after the caller-owned connection seam is propagated through every store and orchestration path. Inject the writer commit between actual comparison alternatives, assert one generation across all alternatives, verify a fresh reader sees the committed generation, and assert that no persistence write occurs on the query-only connection.
