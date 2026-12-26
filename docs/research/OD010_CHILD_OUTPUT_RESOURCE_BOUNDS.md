# OD-010 child-output resource bounds (R344)

**Status: research finding and implementation plan. No production change or benchmark result.**

## Finding

The current `run_one()` invokes the child with `subprocess.run(..., capture_output=True, text=True, timeout=60)`. Python buffers the complete stdout and stderr streams before returning. The timeout bounds elapsed execution time, but it does not bound bytes emitted during that interval. A child that writes continuously can therefore make the parent harness accumulate a large amount of memory before the deadline. Concurrent runs multiply the exposure by the worker count.

This is a distinct boundary from R343. R343 validates the shape of the final JSON line after subprocess completion; it cannot protect memory already consumed while capturing stdout/stderr. It is also distinct from the raw-input file cleanup checks: the unbounded resource is child output capture, not the temporary input file.

## Evidence and scope

- Static inspection of `benchmarks/probe_od010_resource_telemetry.py` on `main`: `run_one()` uses `capture_output=True`, then inspects stdout/stderr after `subprocess.run()` returns.
- The child runner's successful protocol is one JSON result line. The parent only retains a 500-character diagnostic tail for non-zero exits, so full-stream retention is unnecessary for the harness contract.
- No child-output flood experiment, RSS measurement, local test, pytest, Ruff, or full OD-010 sweep was run in this research step.
- No evidence establishes an exploitable production issue. This is a resource-bound weakness in a research benchmark harness.
- R343's fail-closed JSON shape validation is on a separate unmerged branch/PR and does not change the current `main` snapshot inspected here.

## Recommended bounded contract

Use an explicit output budget, independent for stdout and stderr, with conservative defaults such as 64 KiB stdout and 16 KiB stderr. Treat exceeding either budget as a harness failure, not a parser rejection or accepted sample. Preserve only a bounded diagnostic tail.

The implementation must enforce the budget while the child is running. Checking file size only after exit, or truncating strings after `capture_output=True`, does not bound memory (and file redirection alone merely moves an unbounded stream to disk).

A robust implementation should:
1. drain stdout and stderr incrementally in bounded chunks while the process runs;
2. retain no more than each stream's configured budget;
3. detect the first byte beyond the limit and terminate/reap the child promptly;
4. preserve the existing wall-clock timeout and ensure timeout/overflow paths reap the process;
5. preserve a bounded stderr/stdout diagnostic tail and classify output overflow distinctly;
6. keep raw-input cleanup in the existing `finally` path;
7. define process-tree termination semantics for Python and Node child runners, rather than assuming killing only the direct PID always stops descendants.

The exact mechanism (selectors on supported POSIX platforms, or dedicated bounded reader threads with carefully joined lifecycle) should be selected after checking the repository's supported operating systems. Avoid `communicate()` with unbounded PIPE buffers and avoid a post-hoc length check.

## Regression matrix for a follow-up implementation

- stdout exactly at limit: child completes and protocol is parsed;
- stdout one byte over limit: rejected with an output-limit diagnostic and child reaped;
- stderr exactly at limit: normal exit diagnostics remain available;
- stderr one byte over limit: rejected/terminated under the documented policy;
- simultaneous stdout and stderr flooding: neither pipe can deadlock the child or exceed retained-memory bounds;
- continuous output until wall timeout: timeout remains bounded and process is reaped;
- overflow during concurrent workers: each future returns a rejected sample; no future exception aborts the sweep;
- all success, non-zero, timeout, overflow and barrier-failure paths remove the raw input file;
- diagnostics remain bounded and do not echo arbitrarily large child output.

## Suggested acceptance evidence

Run focused tests for each boundary and cleanup path, then exact-head CI. Separately execute a synthetic flood probe at 1/4/16 workers and record peak parent RSS, child exit/reap status, retained output bytes, elapsed time, runtime/platform and exact commit. Keep synthetic results separate from production capacity claims.

## Decision

Recommend implementing bounded streaming capture before using OD-010 concurrency sweeps as a trustworthy memory-pressure instrument. This finding is research-harness-only; it does not authorize production parser/runtime/API/schema changes. Production Outbox T2 remains BLOCKED.
