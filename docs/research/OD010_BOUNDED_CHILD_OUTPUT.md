# OD-010 bounded child-output capture

**Status: research-harness resource-bound correction. No production limit or capacity claim.**

## Finding

The telemetry driver previously used `subprocess.run(capture_output=True)`. Its 60-second timeout bounded elapsed child execution, but Python retained the complete stdout and stderr in memory until process completion. Any post-hoc truncation of an error string happened after that allocation. A noisy or compromised child could therefore make the parent harness retain arbitrarily large output during the timeout window.

## Implemented harness contract

The research driver now uses `_run_child_bounded()`:

- stdout and stderr are drained concurrently by dedicated reader threads, avoiding the classic full-pipe deadlock;
- each stream retains only its trailing 64 KiB by default, with an 8 KiB read chunk;
- excess bytes are discarded while draining continues, and a per-stream truncation flag is recorded;
- truncated stdout is rejected as an invalid measurement rather than attempting to parse potentially incomplete JSON;
- stderr diagnostics retain a bounded tail, preserving the most recent failure context;
- the existing 60-second timeout remains, and POSIX timeout cleanup kills the dedicated child process group so descendants do not keep inherited pipes open;
- temporary raw-input cleanup remains in the caller's `finally` block.

The memory bound applies to retained user-space output per child (at most 128 KiB plus fixed read/thread/runtime overhead), not to total process RSS, kernel pipe buffers, descendants' own memory, or the operating system as a whole. It is not a sandbox or a production parser limit.

## Regression coverage added

- bounded tail retention and explicit truncation on a large synthetic byte stream;
- simultaneous stdout/stderr flood beyond the pipe buffer, proving both streams continue draining while retained buffers stay at the configured limit;
- preservation of terminal markers in the retained tails;
- rejection of truncated stdout instead of parsing partial JSON;
- existing success, non-zero exit, timeout, barrier failure, and temporary-file cleanup contracts retained.

## Validation and evidence limits

- Changes were made through GitHub Contents API; no local checkout was available.
- pytest and Ruff were not run in this batch. Exact-head CI is required before treating the tests as verified.
- The flood regression is a deterministic correctness test, not an RSS benchmark. No RSS, throughput, latency, or capacity result is claimed.
- The standalone OD-010 telemetry sweep was not run.
- No production parser/runtime/API/schema, workflow, provider, Outbox, deployment, release, or `main` changes were made. T2 production Outbox acceptance remains BLOCKED.


## Execution-stage missingness classification

Each child result now carries a bounded `measurement_outcome` label:
`completed-child`, `non-zero-exit`, `timeout`,
`start-barrier-failure`, `invalid-output`, `decode-error`, or
`process-launch-error`. The concurrent aggregate reports
`cpu_measurement_missing_by_execution_outcome` alongside the existing
acceptance-based breakdown. Missing, malformed, or future-unknown labels are
counted as `outcome-unclassified`; the buckets must sum exactly to the
missing CPU-measurement count.

These are harness-observed stages, not diagnoses of OS, runtime, scheduler,
or kernel root causes. A completed child with absent CPU counters remains an
unresolved telemetry omission. A child with valid counters is counted as
measured regardless of whether its parser acceptance result is true or false.

The two research changes are intentionally combined here: execution-stage
classification is layered onto `_run_child_bounded()`; no
`subprocess.run(capture_output=True)` fallback is reintroduced.


## Bounded timeout cleanup and process reaping (R357)

The timeout path now uses `_bounded_terminate_and_reap()` rather than an
unbounded `process.wait()`. It sends termination, waits with a finite cleanup
budget, retries termination once if the process handle is not reaped, and
returns an explicit boolean indicating whether reaping completed. Both the
direct-child timeout path and the inherited-pipe EOF timeout path use this
same helper. Reader-thread joins remain individually bounded.

The helper's contract is deliberately narrower than a universal process
supervisor: it bounds the caller's wait and retry sequence, but an operating
system may still fail to reap a process within the configured cleanup window.
In that case the caller still reports `TimeoutExpired`; it does not claim that
the process was successfully reaped. The tests exercise both successful
reaping and a synthetic process that never exits, asserting that every wait
has a finite timeout and that termination is retried exactly once.

No local pytest/Ruff or runtime benchmark was executed in this connector-backed
batch. Exact-final-head CI remains required. This does not establish a hard
operating-system cleanup guarantee or a production isolation boundary.

## Timeout covers inherited pipe lifetime

The timeout budget now covers both direct-child execution and reader completion.
A child that exits while a descendant retains an inherited stdout/stderr descriptor
cannot leave the parent blocked forever in a reader-thread join. On POSIX, the
probe uses its dedicated process group to terminate remaining descendants when
EOF is not observed before the shared deadline, then reports TimeoutExpired. A
regression starts a short-lived parent with a long-lived inherited-pipe child
and verifies bounded return. This is process-group cleanup for the research
harness, not a general-purpose cross-platform process supervisor.
