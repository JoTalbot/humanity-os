# Research: SQLite lease recovery for provider-capacity slots

**Status:** research-only prototype; no production behavior is changed.

## Question

Can a durable owner-aware registry recover a capacity slot after a worker dies, while preventing the previous owner from releasing a slot that has already been reassigned?

## Prototype

Run:

```sh
python benchmarks/probe_sqlite_capacity_lease_recovery.py
```

The dependency-free probe creates a one-slot SQLite registry. A spawned worker acquires the slot and is terminated without release. The parent verifies that the lease is not reclaimed before its TTL, waits for expiry, then acquires the same slot under a higher monotonically increasing fencing token. It finally attempts a release using the dead worker's old owner/token pair.

Expected invariants:

- acquisition is serialized with `BEGIN IMMEDIATE`;
- a live, unexpired lease is not handed to a second owner;
- an expired lease can be reclaimed;
- each slot's generation increases on every successful acquisition;
- an old owner/token pair cannot release a newer owner's lease;
- the current owner can release its own lease.

## Observed result

Linux / Python 3.13 standalone smoke:

```text
terminated_worker_exitcode=-15
old_lease=(0, 1)
replacement_lease=(0, 2)
stale_owner_release_accepted=False
current_owner_release_accepted=True
PASS: lease expires after worker death; slot is reclaimed with a higher token
```

This demonstrates a viable recovery mechanism for a same-host SQLite prototype, unlike a raw semaphore whose permit remains consumed after abrupt process death.

## Contention follow-up

The probe now holds a competing `BEGIN IMMEDIATE` transaction while the contender reaches an instrumented hook immediately before its own blocking `BEGIN IMMEDIATE` call. Only after that synchronization event does the test hold the lock for at least 650 ms before allowing acquisition to proceed. It verifies that the new lease is still unavailable to a second owner immediately afterward. This removes the prior scheduler/sleep race in which the contender could start late and miss the contention window. This guards against computing `expires_at` before waiting for SQLite's write lock, which can otherwise create an already-expired lease. All registry write methods now sample wall-clock time only after obtaining the write transaction. Connections are explicitly closed; transaction failures roll back before propagating.

## Correctness requirements before production use

1. **Lease duration and renewal:** the holder must renew before expiry. Choose TTL and heartbeat interval with explicit scheduling, database-lock, and process-pause margins. A delayed heartbeat can cause a live worker to lose its lease.
2. **Fencing must reach the protected resource:** a monotonically increasing token is useful only if the downstream operation rejects stale tokens. A generic provider API usually does not accept an application fencing token, so the registry alone cannot prevent a paused old worker from continuing a provider request after its lease expires.
3. **No implicit cancellation guarantee:** lease expiry does not prove that provider work stopped. Reassignment can therefore temporarily overlap an old in-flight request unless the work can be cancelled/terminated or the provider itself enforces quota.
4. **Clock semantics:** this prototype uses local wall-clock time and is intended for a single host. Multi-host leases need a coordinator clock or database-side time semantics, plus explicit clock-skew assumptions.
5. **Durability and recovery:** define SQLite journal/synchronous settings, database location, backup/restart behavior, disk-full handling, corruption handling, and bounded lock acquisition. Coordinator failure must fail closed rather than silently fall back to independent local limits.
6. **Owner identity:** production owner IDs must include a process/worker incarnation (generation or random boot UUID), not only a reusable PID or hostname.
7. **Capacity changes:** slot creation/removal and configuration changes need a transactional migration protocol; this probe initializes a fixed capacity and does not test resizing.
8. **Fairness and overload:** this prototype is first-available, not fair. Production callers need bounded admission waits, cancellation semantics, and observability for lease expiry/recovery.

## Recommendation

Treat this as a research candidate, not a drop-in replacement. The SQLite pattern can recover abandoned bookkeeping state, but cannot by itself prove the old provider operation has ceased. For same-host multi-process deployments it may be worth a controlled prototype behind a coordinator abstraction, with downstream fencing where supported and conservative fail-closed behavior. For multi-host operation, evaluate a transactional database or dedicated coordinator with server-side lease time and fencing.

Do not blindly release a semaphore permit when a worker disappears. Use owner/token-conditional transitions, and do not claim provider concurrency is bounded solely because the registry says a lease expired.

## Evidence boundary

This is a synthetic local multiprocessing + SQLite experiment. It does not test HUMANITY OS runtime, ModelGateway, ASGI lifecycle, real provider requests, concurrent acquisition stress, multi-host clock skew, database failover, or downstream fencing enforcement. It does not establish a production defect or production readiness. No runtime, API, schema, auth/ACL, dependency, provider default, or CI workflow is changed.
