# Bounded process cleanup: SIGTERM-to-SIGKILL escalation

Status: research-only process-lifecycle probe. It is not an Outbox runtime
component and does not authorize dispatch or provider delivery.

## Question

Does the cleanup contract remain bounded when a child process deliberately
ignores SIGTERM?

## Finding

The current SQLite contention research cleanup path terminates live workers
and then calls an unbounded `join()`. That is normally sufficient for a
cooperative child, but it does not guarantee bounded teardown if a child has
installed a SIGTERM ignore handler or otherwise does not exit on TERM.

This probe uses a disposable child that explicitly ignores SIGTERM. The parent
waits for confirmation that the handler is installed, sends TERM, waits for a
short grace interval, escalates to KILL if the child remains alive, and then
performs a bounded final join. The helper fails closed if the process remains
alive or has no exit status after the final join.

## Execution

From the repository root:

```sh
python benchmarks/probe_outbox_kill_escalation.py --rounds 5
pytest -q tests/test_outbox_kill_escalation_probe.py
```

The expected result is five completed children, five kill escalations, and an
unchanged active-child PID set. The checked-in CLI and pytest adapter require
execution in a full repository checkout; connector-side source presence is not
execution evidence.

## Limits and adoption gates

- The experiment uses POSIX `fork`, signals, and a synthetic child; it is not
  portable proof for Windows or every process state.
- SIGKILL cannot immediately resolve an uninterruptible kernel wait; the
  bounded final join therefore raises rather than silently claiming cleanup.
- It does not measure process-tree descendants, queue feeder threads, OS
  resource handles, SQLite locks, or temporary-directory cleanup under a
  production worker.
- The existing Outbox contention probe remains a disposable SQLite model.
  Production adoption still requires a real Outbox store, worker lifecycle,
  lease/recovery tests, and independent security review.

No production code/schema, API, dependency, credential, provider, workflow,
runtime, deployment, release, or main change is included.
