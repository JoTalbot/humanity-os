# OD-010 telemetry JSONL summary prototype

Status: research-only utility. It summarizes an existing telemetry run; it does not execute the benchmark, alter production behavior, or select resource limits.

## Run

After the raw-input telemetry harness has produced od010-resource-telemetry.jsonl:

    python benchmarks/summarize_od010_resource_telemetry.py od010-resource-telemetry.jsonl

Use --output summary.json to save the summary, or pass - (the default) to read JSONL from standard input.

## What it checks

- One environment record and one startup baseline per runtime.
- The expected 18 isolated input shapes × five repetitions for Python and JavaScript.
- The expected 1/4/16-worker concurrency matrix × five repetitions for each runtime.
- Duplicate records and malformed JSONL, with line-numbered errors.
- Missing samples are reported as incomplete rather than silently treated as zero.

## What it reports

- Median and nearest-rank p95 for elapsed time and available child metrics.
- Accepted versus rejected/failed isolated samples.
- Per-child RSS high-water marks as a separate distribution. It never sums process maxima and calls the result aggregate memory.
- Aggregate cgroup peak statistics only for samples that simultaneously report a successful reset, dedicated-cgroup-experiment scope, and the exact verified membership-preflight reason. The summarizer independently requires numeric pre-reset peak/current, reset readback, and post-run peak values; reset readback must be no greater than pre-reset current and strictly below the prior peak. The summarizer accepts the telemetry harness's decimal-string representation for current counters, converts it only for comparison, and requires the final peak to be no lower than both the reset readback and post-run current sample. Ambient, inconsistent, or otherwise unattributed high-water marks are excluded.

The summary is a compact view, not a replacement for the raw JSONL. Preserve the raw output, source commit, OS/kernel, runtime versions, and dedicated-cgroup setup together. A complete synthetic or parser-only run is not production workload evidence; no limit, SLO, or capacity guarantee is inferred.

## Validation

The companion unit tests use synthetic JSONL records to verify complete/incomplete matrices, duplicate rejection, malformed-line diagnostics, and the fail-closed aggregate-memory inclusion rule. They do not claim that the underlying benchmark or a live cgroup experiment has run.
