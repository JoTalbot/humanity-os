# Upload spool writer/cleanup coordination protocol

**Status:** research-only POSIX prototype; no production lock or startup integration.
**Owner:** Agent 5
**Date:** 2026-12-28

## Problem statement

The directory-descriptor prototype pins the spool directory, but the child-entry
probe proves that `stat(name)` followed by `unlink(name)` can delete a
replacement created by a concurrent writer. There is no portable pathname-only
sequence that atomically says "unlink this name only if it still refers to the
inode I inspected". Rechecking metadata immediately before unlink only narrows
the race; it does not close it.

## Prototype

`research_prototypes/upload_spool_lock.py` now provides two context managers:

- `writer_lock(directory)`: shared `flock`, intended to cover the complete
  staged-upload lifecycle, including create/write/publish/discard.
- `cleanup_lock(directory)`: exclusive `flock`, intended to cover the entire
  enumerate/check/unlink sweep.

Both open the spool directory with `O_DIRECTORY | O_NOFOLLOW`, open a stable
lock entry relative to that descriptor with `O_CREAT | O_RDWR | O_NOFOLLOW`,
require a regular file, compare the opened inode with the current directory
entry, acquire `flock`, and then compare the opened inode with the named entry
again before yielding. The post-acquisition check detects a deterministic
replacement in the open/validate-to-flock window and fails closed rather than
letting the process enter a critical section on an unlinked inode. The lock
entry is not an orphan candidate and must never be removed/recreated during
cleanup.

This is a testable protocol skeleton, not an enforcement mechanism for the
application: no current upload writer or cleaner has been wired to it. The
prototype does not itself verify directory ownership/mode or protect against
a privileged actor replacing the lock entry after validation. Those are
deployment trust-boundary requirements.

## Current test evidence

`tests/test_upload_spool_lock.py` adds POSIX multiprocess probes for:

1. Two independent writer processes concurrently holding shared locks.
2. An exclusive cleaner waiting until an active shared writer exits.
3. Kernel lock release after a writer process exits abruptly while holding it.
4. A negative control showing that a non-cooperating actor can still mutate
   files while the exclusive advisory lock is held.
5. Rejection of a symlink at the lock pathname.
6. A deterministic lock-path replacement between the initial inode check and
   `flock`; the post-acquisition identity check must reject it before entering
   the critical section.

These tests are committed. The original five-test multiprocess suite passed
in exact-head CI #52213972883 on the earlier PR head; the new deterministic
lock-path replacement regression and post-acquisition recheck have not yet
been executed by CI on the current branch head. No local execution is claimed.
The crash test proves lock release only; it does not prove a spool grace-period
policy. The tests do not yet measure lock latency, starvation, upload
throughput, or lock-path replacement under adversarial directory permissions.

## Important limitations

- Advisory locks do not constrain non-cooperating processes. A single writer
  that omits the lock invalidates the coordination guarantee.
- Locking a pathname is insufficient if participants can replace the lock file
  or resolve different spool directories. Directory ownership/permissions and
  stable inode identity are part of the trust boundary.
- POSIX `flock` behavior and semantics vary across operating systems and
  filesystems. Do not assume reliable cross-host coordination on NFS, SMB,
  FUSE, or container overlay mounts without testing the exact deployment.
- A process crash normally releases its kernel-held lock, but it may leave
  partially written spool entries. The age/grace policy remains necessary.
- Holding a shared lock for an entire large upload can delay cleanup; an
  exclusive cleanup lock can delay new uploads. Measure tail latency and
  starvation under realistic workloads.
- Threads and processes must not accidentally share/reuse a lock descriptor in
  a way that changes lock lifetime or ownership assumptions.
- The current test uses the POSIX `fork` multiprocessing context. Windows
  requires a separate implementation and test suite; other POSIX platforms
  still need explicit CI validation.

## Required evidence before production consideration

1. Run the new multiprocess tests repeatedly on supported Linux local filesystems.
2. Add a process-crash + grace-period test proving recent partial uploads survive.
3. Add lock-path replacement/permission tests for the actual deployment owner,
   group, and mode model.
4. Add cancellation, worker restart, and process-crash stress cases.
5. Measure upload duration/size, worker count, cleanup frequency, lock wait
   p50/p95/p99, writer throughput, cleanup duration, and maximum cleanup wait.
6. Validate every supported POSIX OS and filesystem. Treat NFS, SMB, FUSE, and
   overlay mounts as unsupported until individually tested.

## Decision

Do not wire the directory-descriptor sweep or this lock prototype into
application startup. The dirfd sweep is safe against root-path substitution
but not concurrent child mutation. The cooperative lock is a plausible
single-host design, but it becomes a correctness guarantee only after every
writer path participates, the lock inode is protected, and multiprocess
failure/stress tests pass. If these conditions cannot be guaranteed, retain
exclusive-startup cleanup or choose a storage design with transactional
ownership/leases.

This document is a research protocol and test plan, not an implementation or
claim of production safety.
