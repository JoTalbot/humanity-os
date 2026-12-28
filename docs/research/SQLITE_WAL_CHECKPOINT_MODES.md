# SQLite WAL checkpoint modes with a pinned reader

## Question
How do PASSIVE, FULL, RESTART, and TRUNCATE checkpoints report progress when an older read transaction still needs WAL frames?

## Method
The probe creates a WAL database with automatic checkpoints disabled, opens a read transaction and establishes its snapshot, then commits additional rows on a separate writer connection. It executes each checkpoint mode with a zero-millisecond busy timeout. A control releases the reader before checkpointing.

Run: python benchmarks/probe_sqlite_wal_checkpoint_modes.py
Tests: pytest -q tests/test_sqlite_wal_checkpoint_modes.py

The experiment uses only Python's standard-library sqlite3 module. Regression tests assert relational invariants rather than exact frame counts, which vary by SQLite build and page layout.

## Observations (Python sqlite3 / SQLite 3.46.1, Linux)
With the old reader pinned, the local reproduction returned:

| Mode | busy | log frames | checkpointed frames |
| --- | ---: | ---: | ---: |
| PASSIVE | 0 | 116 | 14 |
| FULL | 1 | 116 | 14 |
| RESTART | 1 | 116 | 14 |
| TRUNCATE | 1 | 116 | 14 |

The WAL remained 477,952 bytes in this run. After releasing the reader, all four modes reported no busy condition and completed all frames; TRUNCATE reduced the WAL file to zero bytes.

## Interpretation
- A zero PASSIVE busy result does not mean the checkpoint caught up. Compare checkpointed_frames with log_frames and observe WAL size over time.
- FULL, RESTART, and TRUNCATE have stronger completion requirements. With a zero busy timeout, a pinned reader can make them report busy while leaving the checkpoint incomplete.
- A busy result is a checkpoint-progress signal, not evidence of data loss. Retry policy should be bounded and should not turn reader latency into unbounded request latency.
- A successful checkpoint is not equivalent to a guarantee that the WAL file is truncated; truncation is specific to TRUNCATE and depends on the checkpoint completing.

## Limits
This is a controlled local experiment, not a production workload benchmark. It does not establish latency distributions, behavior under every VFS/filesystem, power-loss durability, multi-process scheduling, or effects of application-specific transaction lifetimes. Frame counts and timings are not portable constants. No production checkpoint policy or defaults are changed.
