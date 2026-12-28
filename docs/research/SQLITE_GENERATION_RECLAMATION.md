# Safe reclamation of immutable SQLite backup generations

**Status:** research design; not implemented in production  
**Owner:** Agent 5  
**Date:** 2026-12-28  
**Decision: close** — the design-only investigation is complete; defer implementation until the supported OS/filesystem matrix and retention policy are approved. Automatic reclamation remains disabled.

## Problem

The immutable-generation prototype intentionally retains every published generation.
This is safe for readers that opened generation N before CURRENT.json advanced to N+1,
but disk use grows without bound. Deleting by age, keeping only the newest N files, or
checking whether a pathname is currently in CURRENT.json is not safe: a reader may
already have opened an older generation, and a publisher may have renamed a new
generation but not yet published its manifest.

## Required safety property

A generation may be unlinked only when all of the following are true:

1. It is not the generation named by the current manifest.
2. No reader can still be using it.
3. No publisher can still publish it or depend on it as an intermediate artifact.
4. The decision is made against a stable view of the publisher/reader set.

A process-local reference count is insufficient because readers and publishers may
run in different processes. PID-only leases are also insufficient: PIDs are reused,
processes can crash without cleanup, and remote/network filesystems may have weaker
locking and cache semantics.

## Candidate protocol: shared/exclusive maintenance lock

For a single-host store on a filesystem with a specifically qualified advisory-lock
primitive:

- Every reader acquires a shared lock before reading CURRENT.json and retains it
  until after its SQLite connection is closed.
- Every publisher acquires the shared lock before creating its staging file and holds
  it through generation publication and manifest replacement. Publishers remain
  mutually concurrent; manifest replacement remains last-writer-wins.
- A collector acquires the exclusive lock. This waits for all cooperating readers and
  publishers to leave their critical sections, then reads CURRENT.json once and
  removes only complete generation files that are not current.
- Staging files are considered only while holding the exclusive lock. A collector may
  remove recognized staging artifacts because no cooperating publisher can still own
  one; an age threshold can be an additional conservative policy, not the proof that
  an artifact is abandoned.
- Lock acquisition has a bounded timeout. On timeout or unsupported locking, skip
  collection and retain files.

This protocol is intentionally conservative. A reader holds a shared lock for its
entire connection lifetime, so a long-running reader delays collection but never
loses its generation. Publishers do not need an exclusive lock because generation
names are unique and manifest replacement is atomic. If publication ordering or
compare-and-swap semantics become requirements, a separate publisher-serialization
mechanism is needed.

### Lock-file invariants

The lock object is part of the correctness protocol, not disposable metadata:

- Use one stable lock-file pathname inside the private store directory. Never unlink,
  rotate, or replace the lock file during normal cleanup. If a process locks inode A
  while another process recreates the pathname as inode B, both can believe they
  hold the exclusive lock and reclamation is no longer safe.
- Open the lock file once per lock lifetime and acquire/release the lock on that same
  descriptor. Keep the descriptor alive until the protected operation and associated
  SQLite connection have completed.
- Require a trusted store directory and reject a symlink lock path; use no-follow
  open flags where the platform provides them, then verify the opened object is a
  regular file. This does not defend against a hostile process that can mutate the
  store directory.
- Do not describe the implementation merely as "POSIX locking." Traditional
  process-associated fcntl locks, Linux open-file-description locks, and flock have
  different ownership and close semantics. Select one concrete backend per supported
  platform and test its behavior with independently opened descriptors and processes.
  In particular, closing an unrelated descriptor can release traditional process
  locks on some systems.
- Never silently fall back to process-local locks, PID files, or an unlocked collector
  when the selected backend is unavailable.

The shared lock must be acquired before the manifest read, not after opening the
generation: otherwise a collector could win the interval between manifest selection
and reader registration. Release it only after closing the SQLite connection. The
collector must hold the exclusive lock across manifest read, candidate enumeration,
and unlink operations.

## Limitations and unresolved requirements

- The proposal is single-host and backend-specific. Windows needs a separately
  designed and tested locking implementation; do not silently substitute a weaker
  lock.
- Advisory locks protect only cooperating processes. An external process with write
  access can still replace files or manifests.
- Network filesystems, container volume drivers, and sync folders must not be assumed
  to provide the required lock, cache-coherence, and rename semantics.
- A process crash releases kernel-managed locks for the selected backend, avoiding
  stale lease cleanup, but power-loss durability still depends on filesystem and
  storage guarantees.
- Holding a shared lock for a long reader lifetime can starve a collector. The product
  must choose whether retention is best-effort or whether readers need bounded leases.
- The collector must validate exact generated filenames and regular-file status, never
  follow symlinks, and retain unknown files. A malformed or unreadable manifest means
  no generation is safe to delete.
- This protocol does not solve backup encryption, off-host replication, corruption
  recovery, or restore authorization.

## Validation plan before implementation

1. Add multi-process tests with readers held open across publication and collection;
   assert that a reader opened on N remains queryable while a new reader observes N+1.
2. Kill a reader process while it holds a shared lock; verify the collector proceeds
   only after the kernel releases the lock.
3. Kill a publisher at each publication phase; verify the prior manifest remains
   readable and abandoned artifacts are collectible only under the exclusive lock.
4. Run a collector concurrently with repeated publishers and readers; assert that the
   current generation is never removed and every opened reader remains queryable.
5. Verify stable lock-file inode behavior: demonstrate that replacing/unlinking the
   lock path is prohibited by implementation and add a regression test for independent
   processes opening the same lock object.
6. Inject lock-backend errors, unsupported filesystems, timeouts, malformed manifests,
   symlinks, and unexpected filenames; every uncertain state must retain files.
7. Run on each explicitly supported local filesystem and operating system. Treat
   network filesystems as unsupported until separately qualified.
8. Measure collector wait time and retained bytes under long-lived readers.

## Recommendation

Do not add automatic garbage collection to `KnowledgeStore` or the current backup
workflow yet. Keep immutable generations append-only until the project explicitly
selects a supported OS/filesystem matrix and accepts the reader-lifetime/retention
trade-off. If a prototype is approved, implement the lock protocol behind an opt-in
research interface first; fail closed by skipping collection whenever lock semantics
cannot be established.

## Platform references

The lock-backend distinctions above are based on the Linux man-pages documentation;
they are implementation references, not a cross-platform portability guarantee:

- `flock(2)`: lock ownership is tied to an open file description on Linux; NFS/SMB
  behavior is emulated or mount-dependent, and other systems may implement different
  semantics: https://man7.org/linux/man-pages/man2/flock.2.html
- `fcntl(2)`: traditional record locks are process-associated and closing any file
  descriptor for the file can release that process's locks; Linux OFD locks instead
  attach to the open file description: https://man7.org/linux/man-pages/man2/fcntl.2.html
- Linux OFD lock details: https://man7.org/linux/man-pages/man2/F_OFD_SETLK.2const.html
