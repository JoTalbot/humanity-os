# SQLite WAL checkpoint behavior with staggered readers

## Research question

Can a sequence of overlapping readers keep a WAL checkpoint incomplete after the oldest reader exits, and can a PASSIVE checkpoint report no busy readers while frames remain uncheckpointed?

## Method

The disposable probe creates a WAL database with automatic checkpoints disabled. Two independent child processes establish read transactions at different committed generations:

1. Reader 1 pins `generation-1`.
2. The writer commits `generation-2`; reader 2 then pins that newer snapshot.
3. The writer commits `generation-3`.
4. The probe requests TRUNCATE with both readers present, releases only reader 1, retries TRUNCATE while reader 2 remains, and then requests PASSIVE.
5. It releases reader 2 and retries TRUNCATE.

Each reader reports its process ID and observed generation through a readiness file. Release files coordinate deterministic overlap without relying on scheduler timing. Checkpoint result rows and WAL byte sizes are recorded at each stage.

## Observed result

On the probe's SQLite runtime, both readers observe their intended distinct snapshots. TRUNCATE remains busy and incomplete with both readers present. Releasing the oldest reader does not permit TRUNCATE to finish while the newer reader still holds its snapshot. PASSIVE then reports `busy=0` while its checkpointed-frame count remains below the log-frame count and the WAL file remains non-empty. Only after the final reader exits does TRUNCATE return a zero-frame result and reduce the WAL file to zero bytes.

This demonstrates why `busy=0` from a PASSIVE checkpoint is not, by itself, proof that the WAL has been fully checkpointed or truncated. Consumers must inspect the returned frame counts and apply the completion semantics required by their operation.

## Operational implications

- A restore or maintenance operation that requires a fully checkpointed/truncated WAL must stop admitting new readers and drain all existing readers, not just wait for the oldest known reader.
- A successful PASSIVE call is not an adequate completion predicate when the caller requires all WAL frames to be checkpointed.
- A TRUNCATE attempt that reports busy/incomplete must remain a hard stop; do not remove sidecars or publish a staged database on that evidence.
- Retry policy should be bounded and observable. This probe does not establish a safe production timeout, reader-drain mechanism, or restore integration.

## Evidence limits

This is a same-host, local-filesystem experiment using independent processes and temporary files. It does not establish behavior on network filesystems, cross-host storage, process crashes, power loss, Windows handle semantics, production restore paths, or workload-level starvation rates. It is a deterministic mechanism probe, not an SLO or capacity benchmark. Exact checkpoint counts and WAL byte sizes are SQLite-version/workload dependent; the tests assert ordering and completion invariants rather than fixed counts.

## Output contract

The JSON `result` field is derived from the same invariant predicate used for the process exit code. A failed observation is reported as `FAIL`; it is never labeled `PASS` merely because the experiment completed without raising an exception.

## Reproduction

```bash
python benchmarks/probe_sqlite_wal_multi_reader_starvation.py
pytest -q tests/test_sqlite_wal_multi_reader_starvation.py
```
