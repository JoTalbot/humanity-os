# Research: parser worker cleanup escalation with descendants

## Question

Can a bounded TERM grace period be followed by unconditional process-group
KILL without losing descendants when the direct worker leader has already
exited?

## Prototype

Run on Linux with Python 3.11+:

```sh
python benchmarks/benchmark_parser_worker_cleanup_escalation.py --iterations 5 --grace-ms 120
```

The standard-library-only probe starts an isolated process group. Its child
ignores SIGTERM. It exercises two cases:

1. The group leader and descendant are both alive when cleanup starts.
2. The group leader exits normally while its descendant remains alive.

The cleanup primitive sends SIGTERM to the original process group, observes a
bounded grace interval, sends SIGKILL to that group even if the leader exited,
and reaps the direct child. The descendant check reads Linux
`/proc/<pid>/stat` and treats zombie/dead states as no longer executing.

## Initial observation

On Python 3.13.5 / Linux x86_64 in the isolated execution environment,
three repetitions per case with a 120 ms grace interval passed:

| Scenario | Median cleanup | Maximum |
|---|---:|---:|
| Active leader + descendant | 120.18 ms | 120.21 ms |
| Exited leader + live descendant | 120.16 ms | 120.16 ms |

The measured duration is dominated by the deliberately configured grace
interval. These results demonstrate only that the synthetic process-group
primitive killed the TERM-ignoring descendant in these runs.

## Interpretation and recommendation

- Do not return from cleanup merely because `Popen.wait()` observes the
  leader exit; descendants may remain in the original process group.
- Keep process-group signaling unconditional after the grace interval, then
  reap the direct child.
- The grace duration is a policy trade-off, not a benchmark-derived constant.
  A 120 ms value is only the experiment setting.
- Production adoption should be paired with deterministic tests for active
  leader, exited leader with descendant, caller interruption, communication
  failure, and temporary-file lifetime. Preserve existing timeout/error
  mapping.

## Evidence limits

- This is a synthetic Linux subprocess probe, not an invocation of
  `parse_document_isolated()`, bubblewrap, PDF/DOCX parsers, or the HTTP API.
- It does not test PID/PGID reuse races, PID namespaces, cgroups, concurrent
  requests, resource limits, or OS-specific behavior outside Linux.
- The small sample is a correctness smoke, not a statistically useful
  performance benchmark or production SLO measurement.
- No production cleanup behavior, API/schema, authorization, workspace policy,
  CI workflow, or dependency was changed.
