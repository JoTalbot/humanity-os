# HUMANITY OS CLI cold-start research

## Question

What work is paid by lightweight CLI operations that do not need a workspace database, such as `--help` and `--generate-api-token`?

## Source inspection

At the current research base, `src/humanity_os/cli.py` imports `AuthStore` and `KnowledgeStore` at module import time, before `argparse` processes the command line. The token-generation path returns before it creates a database path or constructs either store, but it still pays the Python import cost for those modules. The help path also exits from argument parsing only after the module-level imports have completed.

This is an architectural observation from source inspection, not yet a measured performance claim. It suggests that a lazy-import refactor could reduce startup work for help/token-only commands, but such a change must preserve CLI error behavior and command dispatch.

## Reproducible probe

Run from a source checkout:

```sh
python benchmarks/probe_cli_cold_start.py --repeats  nine
```

Use an integer value, for example `--repeats 9`. The probe launches a fresh interpreter for each sample and measures process wall-clock time for:

- `python -m humanity_os.cli --help`
- `python -m humanity_os.cli --generate-api-token`

It performs one unreported warm-up per case, reports median, nearest-rank p95, min/max, interpreter/platform metadata and output size. The generated token is validated but never printed or stored.

## Safety and scope

- No workspace database is opened; no files are written by the CLI operations under test.
- No HTTP server is started and no provider/network call is made.
- The measurement includes interpreter startup, import work, OS scheduling and filesystem-cache effects.
- The result is a single-host microbenchmark, not an application SLO or proof of user-visible latency.
- No production code, CLI behavior, dependencies, API, auth/ACL, workspace policy or CI workflow is changed by this research artifact.

## Decision criteria

Only consider a follow-up lazy-import implementation if repeated measurements on the same host show a stable improvement beyond run-to-run noise. Any implementation should retain the current early return for token generation, avoid constructing stores for help/token-only paths, and add focused CLI regressions proving that these paths do not create or mutate the configured database. Do not infer a production bottleneck from this probe alone.
