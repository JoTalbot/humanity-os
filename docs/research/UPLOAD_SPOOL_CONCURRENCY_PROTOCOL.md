# Upload spool writer/cleanup coordination protocol

**Status:** design study; no production lock or startup integration.
**Owner:** Agent 5
**Date:** 2026-12-28

## Problem statement

The directory-descriptor prototype pins the spool directory, but the child-entry
probe proves that `stat(name)` followed by `unlink(name)` can delete a
replacement created by a concurrent writer. There is no portable pathname-only
sequence that atomically says "unlink this name only if it still refers to the
inode I inspected". Rechecking metadata immediately before unlink only narrows
the race; it does not close it.

## Candidate protocol: cooperative reader/writer lock

On a single POSIX host, a stable lock file can serialize cleanup against every
process that mutates the spool:

1. Resolve and open the trusted spool directory; require controlled ownership
   and permissions so an untrusted process cannot replace the lock entry.
2. Open a dedicated lock file relative to that directory descriptor with
   `O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC`. Validate with `fstat` that it
   is a regular file. Never include this lock file in the orphan filename
   pattern, and never delete/recreate it during normal cleanup.
3. Each upload writer takes a shared advisory lock before creating or changing
   a spool entry and holds it until the staged entry is fully committed or
   discarded. This includes temporary-file creation, writes, fsync policy,
   rename/publication, and error cleanup.
4. The cleanup process takes an exclusive advisory lock before enumerating
   entries and holds it through all metadata checks and unlink operations.
5. Release the lock only after the complete writer/cleanup critical section.

This is a cooperative protocol, not a defense against a hostile process with
write access to the directory. A single writer that omits the lock invalidates
the guarantee. Every worker, background task, crash-recovery path, and
maintenance command must use the same lock inode and protocol.

## Important limitations

- Advisory locks do not constrain non-cooperating processes.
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

## Required evidence before production consideration

1. Multiprocess test: a writer holds a shared lock while cleanup requests the
   exclusive lock; cleanup must not enter its critical section until the writer
   exits.
2. Multiprocess test: multiple writers may hold shared locks concurrently.
3. Crash test: terminate a writer while it holds the lock; verify the kernel
   releases the lock and the orphan grace period preserves recent partial data.
4. Lock-path substitution test: replace the lock pathname and demonstrate that
   the configured directory permission model prevents untrusted replacement,
   or that all participants verify the same lock inode.
5. Negative test: a deliberately non-cooperating writer demonstrates that
   advisory locking alone cannot prevent child replacement.
6. Stress matrix: upload duration/size, number of workers, cleanup frequency,
   lock wait p50/p95/p99, writer throughput, cleanup duration, and maximum
   cleanup wait. Include cancellation, worker restart, and process crash cases.
7. Platform matrix: Linux local filesystems first; separately validate each
   supported POSIX OS and filesystem. Windows requires a distinct locking
   implementation and test suite.

## Decision

Do not wire the directory-descriptor sweep into application startup based only
on its current tests. It is safe against root-path substitution but not against
concurrent child mutation. A cooperative writer/cleaner lock is a plausible
single-host design, but it becomes a correctness guarantee only after every
writer path participates, the lock inode is protected, and multiprocess
failure/stress tests pass. If these conditions cannot be guaranteed, retain
exclusive-startup cleanup or choose a storage design with transactional
ownership/leases.

This document is a research protocol and test plan, not an implementation or
claim of production safety.
