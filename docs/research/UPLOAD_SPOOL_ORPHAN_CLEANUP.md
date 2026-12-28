# Upload spool orphan cleanup: startup-only research probe

**Status:** research-only prototype; not wired into application startup.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

The upload-spool lifecycle probe proves cooperative cancellation cleanup, but
Python cleanup handlers cannot run after SIGKILL, interpreter crash, or power
loss. A future disk-backed upload path therefore needs a bounded way to remove
abandoned staging files without deleting an active upload.

## Candidate protocol

The prototype implements a deliberately narrow startup sweep:

- only direct children named humanity-upload-*.part are candidates;
- only regular files are eligible; symlinks and directories are skipped using
  lstat, so the sweep does not follow links;
- files newer than a configurable grace period are retained;
- unrelated files and nested paths are untouched;
- missing entries caused by benign races are counted rather than treated as
  fatal errors;
- the spool root itself must be a real directory, not a symlink.

The function reports removed, recent, non-regular, and vanished entry counts.
The threshold and clock are injectable to make tests deterministic.

## Critical safety precondition

This is **not** a concurrent janitor. Invoke it only in an exclusive startup
window before any process or worker can accept uploads or create/refresh spool
files. In a multi-worker deployment, run it once in a single pre-fork/leader
phase, not independently in every worker. If the application cannot establish
that exclusion, do not run this prototype: use an explicit cross-process lease
or lock protocol instead.

The age threshold is a conservative retention grace period, not proof that a
file is orphaned. It protects against stale timestamps and operational delay
only when the exclusive-startup precondition holds.

## Validation

Run:

    pytest -q tests/test_upload_spool_orphan_sweep.py

Coverage includes old-vs-recent files, strict filename scoping, symlink and
directory rejection, non-recursion, missing roots, symlink roots, and invalid
thresholds. The tests are deterministic and make no timing/SLO claim.

## Limits and next experiments

- No production ASGI integration or startup hook is changed.
- No multi-process or multi-host coordination is implemented.
- No claim is made about Windows ACLs, open-handle deletion semantics, network
  filesystems, disk quotas, or crash consistency of directory metadata.
- A production design needs a single-writer startup guarantee or a reviewed
  lease/lock protocol, plus spool-directory ownership, free-space monitoring,
  aggregate quotas, and an operational recovery policy.
