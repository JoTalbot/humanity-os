

## Multi-process follow-up prototype

The follow-up harness is `benchmarks/benchmark_sqlite_wal_multiprocess.py`. It is deliberately separate from the single-writer threshold matrix above and adds:

- Independent writer processes, each with its own SQLite connection and per-connection `wal_autocheckpoint` setting.
- Zero or more query-only reader processes that establish a read transaction before writers start and retain that snapshot until the writer phase completes.
- A parent-process `PRAGMA wal_checkpoint(PASSIVE)` sampler during concurrent writes, recording busy status, log/checkpointed frames, checkpoint call duration, and observed WAL sidecar bytes.
- Per-commit latency distributions across all writers, exact committed-row accounting, reader snapshot stability assertions, and a final TRUNCATE checkpoint check.
- CLI controls for writer/reader count, thresholds, transaction count, row batch size, payload size, and checkpoint sampling interval.

Run a reduced smoke matrix with:

```bash
python benchmarks/benchmark_sqlite_wal_multiprocess.py --writers 2 --readers 1 --thresholds 0,100 --transactions 12 --rows-per-transaction 2 --payload-bytes 256 --checkpoint-interval-ms 2
```

This commit adds the harness only; **no multi-process measurements are claimed yet**. The results must be collected on the exact committed script and runtime before interpretation. In particular, a PASSIVE checkpoint's `busy` field alone is not a complete contention signal: compare `log_frames` with `checkpointed_frames` and track checkpoint duration while old readers remain active. The harness remains a synthetic local probe, not application traffic or a production WAL-policy recommendation.
