# Multi-process SQLite contention soak research

Status: prototype only. This document does not claim production behavior or a validated performance result.

## Research question

The existing concurrent reader/writer probe uses threads in one process. This follow-up explores whether independent OS processes expose additional lock contention and busy/locked failures, while making workload shape configurable.

## Reproduction

Run separate disposable fixtures so journal modes are not pooled:

```bash
python benchmarks/prototype_sqlite_multiprocess_soak.py --journal-mode WAL --rounds 5
python benchmarks/prototype_sqlite_multiprocess_soak.py --journal-mode DELETE --rounds 5
```

Useful controlled variants:

```bash
python benchmarks/prototype_sqlite_multiprocess_soak.py --journal-mode WAL --readers 4 --writers 2 --operations 100 --hold-ms 2 --page-size 4096 --checkpoint-policy PASSIVE
python benchmarks/prototype_sqlite_multiprocess_soak.py --journal-mode WAL --readers 2 --writers 4 --operations 100 --hold-ms 5 --checkpoint-policy FULL
```

The default is deliberately small: three independent rounds, two reader processes, two writer processes, 40 writer transactions per process, 80 read attempts per reader, 1 ms writer hold time inside each explicit `BEGIN IMMEDIATE` transaction, 4096-byte pages, and a 5-second SQLite busy timeout. `--rounds` accepts 1..20; every round gets a fresh temporary database. The multiprocessing start method is `spawn` so every worker owns its own connection in an independent process.

## Measurements and invariants

- Per-round reader SELECT latency and writer transaction/commit latency: count, p50, nearest-rank p95/p99, and max.
- Repeated-run aggregate summarizes the distribution of each round’s p50/p95/p99 values; it deliberately does not pool all operation samples across rounds. Total operations, commits, busy errors, and each round’s final counter are reported separately.
- Completed read operations, successful writer commits, busy/locked errors, final counter value, and process exit codes.
- The final counter must equal the number of successful writer commits; partial progress is reported rather than silently treated as the requested write count.
- Worker joins have a shared wall-clock deadline. Remaining workers are terminated and the run fails explicitly.
- Page size is set and verified before journal mode is enabled.
- WAL-only follow-up pins a read transaction, commits eight writes from another connection, runs the selected checkpoint policy, verifies the pinned snapshot remains stable, releases it, and requires post-release TRUNCATE to return exactly `(0, 0, 0)` (no busy flag, no remaining WAL frames, and no uncheckpointed frames).

`--checkpoint-policy` accepts `NONE`, `PASSIVE`, `FULL`, `RESTART`, or `TRUNCATE`. It is a separate phase after the multi-process load, not a concurrent checkpoint-under-load measurement. In DELETE mode the checkpoint phase is skipped.

## Interpretation rules

- Keep WAL and DELETE results separate; do not pool samples or infer a universal journal-mode ranking.
- Busy/locked counts are first-class outcomes. The probe does not retry application operations beyond SQLite's configured `busy_timeout`.
- Compare runs only when Python/SQLite versions, page size, process counts, operation counts, hold duration, timeout, and host conditions match.
- Report completed work alongside latency. A low latency from a run that silently lost operations is not a valid result.
- Use repeated paired runs and report run-level distributions before making any performance claim. One local run is exploratory only.

## Evidence boundary

This is a synthetic single-host SQLite fixture. It does not model Humanity OS production schemas, ReasoningEngine query shapes, workspace/principal/authorship predicates, API concurrency, network calls, deployment topology, disk saturation, or production retry policy. It is not evidence for changing WAL defaults, busy timeouts, request limits, or transaction architecture.

The prior thread-based experiment remains the only executed contention evidence in this branch's ancestry. This multi-process prototype and its focused configuration tests have not yet been executed or linted on this branch HEAD. No timings, benchmark pass, pytest pass, Ruff pass, or GitHub Actions success are claimed.


## Source review follow-up — 2026-12-22

A source-level review of the exact prototype identified a scalability hazard in result collection:

- Each worker places its complete latency list in a `multiprocessing.Queue` message.
- The coordinator joins every process before it begins draining that queue.
- At the supported upper bound (up to 5,000 operations per worker), a serialized result can exceed the operating-system pipe buffer. A child queue feeder may then block flushing its payload while the parent blocks in `join()`, creating a coordinator/feeder deadlock or an apparent timeout.
- The default 40-operation workload is small and may not expose this issue; the configurable maximum makes it a real boundary condition.

Recommended correction before relying on large configurations: consume one result per worker while workers are running (using the existing shared deadline), then join/reap processes; alternatively use per-worker pipes with bounded streaming aggregation so latency samples do not accumulate into one large queue message. Preserve explicit worker error reporting and the final-counter invariant.

This is a source inspection finding, not an executed reproduction. The prototype, focused pytest, Ruff, and GitHub Actions have not been run on the exact branch HEAD in this review. No timings or pass claims are added.

### Minimal IPC mechanism reproduction

A disposable Python `multiprocessing.get_context("spawn")` probe sent one queue message containing 100,000 float samples. The parent called `join(timeout=2)` before reading the queue:

- Before draining: child was still alive after the 2-second join timeout.
- Parent then read the queued payload (100,000 samples).
- After draining: child exited normally with exit code 0.

This reproduces the queue-feeder/parent-join blocking mechanism, but it is **not** execution of the repository benchmark and does not establish the exact payload threshold on every OS/Python build. It supports fixing the result-collection order before treating the maximum workload as safe.

## IPC result-collection correction — 2026-12-22

The coordinator now consumes exactly one result message per worker under the shared run deadline **before** joining/reaping child processes. This allows each child queue feeder to finish flushing its potentially large latency payload while the parent actively drains the pipe. After collection, the coordinator joins workers, checks exit codes, and retains the existing timeout/termination and final-counter invariants. Queue cleanup runs in a guaranteed cleanup block.

A focused test verifies that the result collector consumes the expected per-worker messages. This is a regression check for the collection helper; it does not itself reproduce OS pipe saturation. The earlier 100,000-sample spawn probe remains evidence for the underlying queue-feeder/join mechanism.

The exact repository benchmark and focused pytest/Ruff have not yet been executed on this follow-up HEAD. No new benchmark timings or pass/CI claims are made.

## Follow-up source review: partial process-start failure

A further lifecycle gap remains in the coordinator. The loop that calls `process.start()` for each worker, followed by `start_event.set()`, currently executes before the surrounding `try/except` that terminates and joins workers. If a later `Process.start()` raises after one or more earlier children have started, those children may remain blocked on the unset start event while the parent exits through the exception path. This is distinct from the queue-feeder/join deadlock fixed in the IPC-drain follow-up.

Recommended correction: make worker startup part of the same guarded lifecycle; track successfully started children, release the start gate or terminate them on partial startup failure, terminate every live child, and perform bounded joins while preserving the original startup exception. Add deterministic fault-injection coverage where the second process start raises after the first succeeds. This finding is source-inspection only; no reproduction or fix is claimed in this round.


## Checkpoint invariant hardening — 2026-12-22

The post-release WAL checkpoint check now requires the complete SQLite result tuple to equal `(0, 0, 0)`, not merely a zero log-frame count. This rejects a busy result and any remaining or uncheckpointed frames. Focused tests cover each non-zero tuple position and the successful tuple.

## Partial-start lifecycle regression — 2026-12-22

The process-start loop is now inside the guarded coordinator lifecycle. Successfully started children are tracked immediately; on a later startup failure, only tracked children are terminated and joined. A deterministic second-start failure test verifies tracking and cleanup while preserving the injected startup exception.

Validation boundary: these are focused helper-level regression tests and source changes. The exact repository benchmark, full pytest, Ruff, and exact-head GitHub Actions have not yet been executed on this branch. No throughput timings or benchmark pass are claimed.


## Equivalent mechanism harness — 2026-12-22

A standalone harness (not the repository prototype) was executed with Python multiprocessing `spawn`, one reader and one writer, for each journal mode. WAL and DELETE both completed; each writer run committed 40 operations and the final counter was 40. In WAL mode the pinned reader snapshot remained stable while another connection committed eight writes; PASSIVE returned `(0, 51, 43)` with the snapshot pinned, and post-release TRUNCATE returned exactly `(0, 0, 0)`. The harness also exercised a synthetic second-start `OSError` and the strict checkpoint tuple acceptance/rejection cases.

This validates the equivalent lifecycle/checkpoint mechanisms only. It is not execution of `benchmarks/prototype_sqlite_multiprocess_soak.py` or the repository pytest suite, and it does not provide comparable benchmark timings. Exact prototype execution, pytest, Ruff, and GitHub Actions remain outstanding.


## Repeated-run support — 2026-12-22

The CLI now runs 3 independent disposable-fixture rounds by default (`--rounds 1..20`). WAL and DELETE remain separate invocations, so a paired comparison can run the same command shape five times per mode. Each round retains its own operation-level latency summary and correctness counters. The aggregate summarizes the distribution of round-level p50/p95/p99 values; it does not pool operation samples across rounds or hide run-to-run variance. The focused tests cover this aggregation contract and empty-input rejection.

No performance results are claimed until the exact repository probe is executed under matched settings on the target host. A valid comparison should preserve the full per-round JSON for both modes and compare distributions, busy errors, completed work, and final counters—not just aggregate latency.


## Worker cleanup escalation — 2026-12-22

Source review found that the existing failure cleanup called `terminate()` and then performed a bounded `join(2)`, but did not escalate if a child remained alive. A stuck or unresponsive worker could therefore outlive the coordinator's cleanup attempt and interfere with temporary-directory teardown or later benchmark rounds.

The research probe now uses two shared cleanup windows: request termination for all live children, join them against one common deadline, then call `kill()` for any survivors and join again against a second common deadline. Cleanup API errors remain best-effort and do not replace the original startup/collection exception. The regression test uses a stubborn fake process whose `terminate()` does not stop it and verifies that `kill()` is invoked.

This hardens only the disposable research harness. It does not change production process supervision or establish platform-specific termination guarantees. Exact repository benchmark, focused pytest, Ruff, and exact-head Actions remain unexecuted for this follow-up; no runtime PASS, benchmark timing, or CI success is claimed.


## Cleanup deadline regression coverage — 2026-12-22

The follow-up tests now exercise the shared-budget property directly with a deterministic monotonic clock and two slow fake workers. Each phase receives one common one-second window: after the first worker consumes 0.4 seconds, the second receives only the remaining 0.6 seconds. The test checks this independently for terminate/join and kill/join, preventing accidental per-process timeout multiplication as worker counts grow.

A second focused test injects failures from process liveness and join APIs to ensure cleanup remains best-effort. These are helper-level deterministic tests; they do not establish OS-level process termination guarantees. Repository pytest, Ruff, the full benchmark, and exact-head Actions remain unexecuted for this follow-up.


## Final worker-exit verification — 2026-12-22

A bounded join() call does not prove that a child exited. The cleanup helper now performs a final liveness check after the kill/join window and returns any workers that remain alive (or whose liveness cannot be established because the process API raised). The coordinator preserves the original startup/collection exception and attaches the cleanup outcome as an exception note when survivors or unknown states remain.

Focused fake-process tests cover both a worker that remains alive after kill() and a worker whose liveness API fails. This is diagnostic reporting, not a guarantee that the operating system can always reap an uninterruptible process. The exact repository pytest, Ruff, benchmark and exact-head Actions remain unexecuted for this follow-up.


## Spawned-process cleanup smoke coverage — 2026-12-22

The focused test suite now includes a small OS-level smoke case using the `spawn` multiprocessing context. The child signals readiness and then blocks on a separate event; the parent invokes the real `_stop_processes` helper with bounded terminate/kill windows and asserts that no survivor is reported, the process is no longer alive, and an exit code is observable. A `finally` fallback kills and joins the child if an assertion fails, preventing a leaked test process.

This closes part of the evidence gap between fake-process helper tests and actual process APIs: it exercises a real spawned child and the platform's normal termination path. It does not force the kill-escalation path, guarantee cleanup of an uninterruptible OS process, or establish behavior on every supported platform. The repository test, Ruff, full benchmark, and exact-head CI have not yet been executed for this change.

## POSIX kill-escalation smoke coverage — 2026-12-22

A POSIX-only spawned-process test now installs SIG_IGN for SIGTERM in the child, signals readiness, and waits in signal.pause(). The parent invokes the real bounded cleanup helper with a short terminate window; the test requires the child to exit specifically via SIGKILL, with no survivor reported. The test is skipped on non-POSIX platforms because Windows process termination does not expose the same signal contract.

The test includes a finally fallback to kill and join a child if an assertion fails. This is stronger OS-level evidence for the escalation path than a fake process, but it still does not model uninterruptible kernel sleep, process-tree cleanup, or every POSIX runtime. The repository test, Ruff, full benchmark, and exact-head CI remain unexecuted for this change unless separately reported.

## Mixed-worker concurrent cleanup — 2026-12-22

A POSIX-only integration test starts two real spawned children before invoking cleanup once: an ordinary child waiting on an event and a stubborn child that ignores SIGTERM. The expected outcomes are SIGTERM for the ordinary worker and SIGKILL for the stubborn worker, with both reaped and no survivors reported. This covers mixed outcomes within one cleanup pass, complementing the fake partial-start test and shared-deadline unit test.

The test does not prove process-tree termination, cleanup under kernel-uninterruptible sleep, or behavior on non-POSIX systems. Repository pytest, Ruff, full benchmark, and exact-head CI must be run separately before treating the change as validated.
