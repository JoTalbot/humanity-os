

## Multi-process follow-up prototype

The follow-up harness is `benchmarks/benchmark_sqlite_wal_multiprocess.py`. It is deliberately separate from the single-writer threshold matrix above and adds:

- Independent writer processes, each with its own SQLite connection and per-connection `wal_autocheckpoint` setting.
- Zero or more query-only reader processes that establish a read transaction before writers start and retain that snapshot until the writer phase completes.
- WAL sidecar size observation during concurrent writes, without issuing checkpoint calls that would perturb the threshold behavior; one parent-process `PRAGMA wal_checkpoint(PASSIVE)` sample after writers finish while pinned readers are still active.
- Per-commit latency distributions across all writers, exact committed-row accounting, reader snapshot stability assertions, and a final TRUNCATE checkpoint check.
- CLI controls for writer/reader count, thresholds, transaction count, row batch size, payload size, and checkpoint sampling interval.

Run a reduced smoke matrix with:

```bash
python benchmarks/benchmark_sqlite_wal_multiprocess.py --writers 2 --readers 1 --thresholds 0,100 --transactions 12 --rows-per-transaction 2 --payload-bytes 256 --checkpoint-interval-ms 2
```

This commit adds the harness only; **no multi-process measurements are claimed yet**. The results must be collected on the exact committed script and runtime before interpretation. The WAL-size observations during the writer phase are intentionally passive filesystem reads. The single post-write PASSIVE checkpoint records `busy`, `log_frames`, `checkpointed_frames`, and call duration while old readers remain active; `busy` alone is not a complete progress signal, so compare log and checkpointed frames. This avoids the benchmark observer itself advancing checkpoint progress during the write phase. The harness remains a synthetic local probe, not application traffic or a production WAL-policy recommendation.
