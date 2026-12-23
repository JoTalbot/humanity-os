# Research: isolated parser worker cancellation cleanup

## Finding

Static inspection of `parse_document_isolated()` in
`src/humanity_os/isolated_document_parser.py` shows that the parent explicitly
kills the worker process group only for `subprocess.TimeoutExpired`. The
`Popen.communicate()` call is not enclosed by a general `BaseException`
cleanup guard. A caller interruption such as `KeyboardInterrupt` or
`SystemExit` can therefore unwind the function without the same explicit
kill-and-reap path.

The worker is launched with `start_new_session=True`, so cleanup should target
the process group, not just the direct child. The bubblewrap command also uses
`--die-with-parent`, but that does not replace explicit cleanup while the
application parent remains alive.

## Prototype

`benchmarks/probe_parser_worker_cancellation.py` starts a child in its own
session that ignores SIGTERM, injects a deterministic `KeyboardInterrupt`
into the parent after worker startup, then applies a proposed cleanup
primitive: SIGKILL the process group and reap the child. It checks that the
worker is gone and cleanup completes promptly.

Run:

```sh
python benchmarks/probe_parser_worker_cancellation.py
```

The probe is intentionally dependency-free and does not invoke bubblewrap,
parse untrusted documents, or change application code.

## Recommended production acceptance criteria

1. Put process lifetime under a `try/finally` guard immediately after successful
   `Popen`.
2. On every exceptional exit before a normal worker exit, terminate the process
   group (SIGTERM with a short grace period, then SIGKILL), and always reap the
   process.
3. Preserve the existing timeout error mapping and successful output validation.
4. Add deterministic tests for `KeyboardInterrupt`, `SystemExit`, and
   communication I/O failure; assert the process group is gone and the leader
   is reaped.
5. Ensure temporary input/output resources remain alive until the worker has
   exited.

## Evidence boundary

This is a source-level lifecycle finding plus a standalone cleanup prototype.
It is not a reproduced leaked worker in the HTTP server, a security audit, or
proof of a production exploit. The probe tests the proposed process-group
cleanup primitive with a synthetic child; it does not exercise bubblewrap,
parser libraries, API request cancellation, or OS resource exhaustion.

## Review follow-up — 2026-12-23

An independent review comment on PR #1282 stated that the probe omitted
`start_new_session=True`, which would make `os.killpg(process.pid, SIGKILL)`
miss the intended process group. Re-checking the exact merged source disproves
that finding: the committed `Popen(...)` call contains
`start_new_session=True`. The same line is present on current `main`.

The exact fetched probe source was compiled and executed under Python 3.13.
The deterministic interruption run passed: child return code `-9` (SIGKILL),
and measured cleanup time `0.001 s`. This confirms the synthetic process
group primitive in this environment; it does not validate production parser
cancellation or the general production cleanup recommendation above.

The review observation is retained as a stale/incorrect comment, not silently
rewritten. No production runtime, API, schema, authentication, workspace
policy, or CI workflow is changed. Research only; Agent 5 does not merge.
