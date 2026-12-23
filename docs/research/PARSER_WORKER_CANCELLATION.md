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
session that ignores SIGTERM, injects a deterministic `KeyboardInterrupt` into the parent after worker startup,
then applies a proposed cleanup primitive: SIGKILL the process group and reap
the child. It checks that the worker is gone and cleanup completes promptly.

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

No production runtime, API, schema, authentication, workspace policy, or CI
workflow is changed. Research only; Agent 5 does not merge.


## Follow-up: exited leader and surviving descendants

A cleanup helper must not return solely because `Popen.poll()` reports that
the group leader exited. The process group can still contain descendants
started in the same session. The follow-up probe therefore starts a child
that spawns a SIGTERM-ignoring grandchild and exits; cleanup is then invoked
after the leader has exited. The proposed primitive sends SIGKILL to the
original process group unconditionally and calls `wait()` to reap the leader.

Run on Linux:

```sh
python benchmarks/probe_parser_worker_cancellation.py
```

This extends the synthetic experiment only. It does not prove that the
production bubblewrap worker currently leaks descendants: bubblewrap's
`--die-with-parent`, PID namespace, and process-group behavior require
separate integration tests. Production acceptance should test both an active
leader and an already-exited leader with a surviving descendant, in addition
to KeyboardInterrupt, SystemExit, and IPC failures. No production code or
runtime policy is changed.


## Probe correction: zombie-aware descendant observation

The descendant check reads Linux `/proc/<pid>/stat` and treats process states
`Z` (zombie) and `X` (dead) as no longer executing. A successful
`os.kill(pid, 0)` is not a valid liveness assertion by itself: Linux permits
that check to succeed for a zombie that has already stopped executing but has
not yet been reaped by its adopting parent. The probe still waits for the
process to disappear or enter a terminal state, and still fails if it remains
in a runnable/sleeping state through the bounded observation window.

This is an observation correction, not a production cleanup change. It does
not require the probe to reap a non-child descendant (which this process
cannot generally do without subreaper setup). The process-group signal remains
the action under test; the assertion now measures execution state rather than
PID-table presence.
