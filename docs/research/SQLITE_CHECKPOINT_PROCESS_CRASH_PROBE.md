# SQLite checkpoint/cursor process-crash probe

## Question

Does a single SQLite transaction prevent a checkpoint sequence and its pagination
cursor from becoming observably split when the writer process exits abruptly?

The paged-publication planner in
`research_prototypes/quota_checkpoint_publication.py` requires these values to
be persisted atomically. This probe tests that narrow storage primitive against
real SQLite files; it does not implement the external trust-anchor protocol.

## Method

`tests/test_quota_checkpoint_process_crash_probe.py` creates a row containing
an old sequence/cursor pair, then starts a child process. The child:

1. selects one journal mode (`DELETE` or `WAL`) and synchronous setting
   (`FULL` or `NORMAL`);
2. starts `BEGIN IMMEDIATE`;
3. updates the sequence and cursor in separate SQL statements within that
   transaction;
4. terminates with `os._exit` either before or after `COMMIT`.

The parent reopens the database and asserts that it observes either the complete
old pair or the complete new pair. A split pair is never accepted.

A negative-control worker deliberately commits the sequence first and exits
before committing the cursor. The parent must observe the split pair. This
demonstrates that the probe is capable of detecting the failure mode rather
than merely passing because the assertion is insensitive to partial writes.

## Observed experiment

The eight atomic-transaction combinations produced the expected state:

| Journal mode | synchronous | Exit boundary | Observed pair |
| --- | --- | --- | --- |
| DELETE | FULL | before COMMIT | old sequence + old cursor |
| DELETE | FULL | after COMMIT | new sequence + new cursor |
| DELETE | NORMAL | before COMMIT | old sequence + old cursor |
| DELETE | NORMAL | after COMMIT | new sequence + new cursor |
| WAL | FULL | before COMMIT | old sequence + old cursor |
| WAL | FULL | after COMMIT | new sequence + new cursor |
| WAL | NORMAL | before COMMIT | old sequence + old cursor |
| WAL | NORMAL | after COMMIT | new sequence + new cursor |

The negative control adds four expected split-state observations (two journal
modes by two synchronous settings): sequence 10 with the old cursor. These are
intentional demonstrations of a broken two-commit protocol, not accepted
production outcomes.

## Interpretation and limits

- The checkpoint tuple and cursor must be written in the same SQLite
  transaction. Two independent commits do not satisfy the tested invariant.
- A process exit before commit rolled back both updates; a process exit after
  commit exposed both updates in all tested combinations.
- The negative control confirms that a separately committed sequence can
  become visible without its cursor, and that the test detects this split.
- `synchronous=NORMAL` is not thereby proven safe against power loss or OS
  crash. This probe kills only the writer process; it does not cut power, crash
  the kernel, corrupt a WAL, or simulate storage-device write-cache behavior.
- It does not test external anchor CAS, prepare-intent durability, receipt
  atomicity, backup rollback, concurrent writers, or multi-host storage.
- Production acceptance still requires crash/power-loss testing on the
  supported storage stack and an adapter that commits the full checkpoint/cursor
  tuple atomically before external publication.

Research-only. No runtime persistence, quota admission, schema, or deployment
behavior is changed.
