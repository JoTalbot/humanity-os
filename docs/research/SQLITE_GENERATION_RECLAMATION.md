# Safe reclamation of immutable SQLite backup generations

**Status:** research design; not implemented in production  
**Owner:** Agent 5  
**Date:** 2026-12-28  
**Decision:** keep automatic reclamation disabled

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

For a single-host store on a filesystem with documented POSIX advisory-lock semantics:

- Every reader acquires a shared lock before reading CURRENT.json and retains it
  until its SQLite connection is closed.
- Every publisher acquires the shared lock while creating and publishing its unique
  generation. Publishers remain mutually concurrent; manifest replacement remains
  last-writer-wins.
- A collector acquires the exclusive lock. This waits for all current readers and
  publishers to leave their critical sections, then reads CURRENT.json once and
  removes only complete generation files that are not current.
- Staging files are handled separately: remove only while holding the exclusive lock,
  and only when their naming convention and age policy identify them as abandoned.
- Lock acquisition has a bounded timeout. On timeout or unsupported locking, skip
  collection and retain files.

This protocol is intentionally conservative. A reader holds a shared lock for its
entire connection lifetime, so a long-running reader delays collection but never
loses its generation. Publishers do not need an exclusive lock because generation
names are unique and manifest replacement is atomic. If publication ordering or
compare-and-swap semantics become requirements, a separate publisher-serialization
mechanism is needed.

## Limitations and unresolved requirements

- The proposal is POSIX-specific. Windows needs a separately designed and tested
  locking implementation; do not silently substitute a weaker lock.
- Advisory locks protect only cooperating processes. An external process with write
  access can still replace files or manifests.
- Network filesystems, container volume drivers, and sync folders must not be assumed
  to provide the required lock and rename semantics.
- A process crash releases kernel advisory locks, avoiding stale lease cleanup, but
  power-loss durability still depends on filesystem and storage guarantees.
- Holding a shared lock for a long reader lifetime can starve a collector. The product
  must choose whether retention is best-effort or whether readers need bounded leases.
- This protocol does not solve backup encryption, off-host replication, corruption
  recovery, or restore authorization.

## Validation plan before implementation

1. Add multi-process tests with readers held open across publication and collection.
2. Kill a reader process while it holds a shared lock; verify the collector proceeds
   after the kernel releases the lock.
3. Kill a publisher at each publication phase; verify the prior manifest remains
   readable and abandoned artifacts are collectible only under the exclusive lock.
4. Run a collector concurrently with repeated publishers and readers; assert that the
   current generation is never removed and every opened reader remains queryable.
5. Run on each explicitly supported local filesystem and operating system. Treat
   network filesystems as unsupported until separately qualified.
6. Measure collector wait time and retained bytes under long-lived readers.

## Recommendation

Do not add automatic garbage collection to `KnowledgeStore` or the current backup
workflow yet. Keep immutable generations append-only until the project explicitly
selects a supported OS/filesystem matrix and accepts the reader-lifetime/retention
trade-off. If a prototype is approved, implement the lock protocol behind an opt-in
research interface first; fail closed by skipping collection whenever lock semantics
cannot be established.
