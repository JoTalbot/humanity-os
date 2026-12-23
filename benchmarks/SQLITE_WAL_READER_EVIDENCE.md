# SQLite WAL pinned-reader evidence follow-up

## Finding

The multiprocess probe's reader_snapshots_stable field was emitted as the literal True after worker exit checks. The reader process did independently compare its before/after row counts and raised on mismatch, so a failed reader would normally make the parent fail via the process exit code. However, the JSON report did not carry the reader's observed count or its explicit result; the field was an inference encoded as a constant rather than an auditable measurement.

## Change

- Give each reader a stable numeric identity.
- Send a terminal observation containing initial rows, observed rows, stability, and any reader-side error back to the parent.
- Derive reader_snapshots_stable from the complete set of reader observations.
- Fail closed if a reader exits without a terminal observation or reports a mismatch.
- Extend the 24,000-commit subprocess regression to assert the exact reader observation.

## Evidence boundary

This is a measurement/reporting correctness improvement, not a new performance result. No benchmark timing, WAL size, production workload, durability, crash-recovery, or production WAL-policy claim is made. The multiprocess probe remains synthetic and uses a temporary file-backed SQLite database.
