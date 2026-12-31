# SQLite authority-promotion witness prototype

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research-only local fixture. This is not an independent anti-rollback
authority, production authorization service, or proof of exactly-once delivery.

## Model

The prototype adds a durable authority identity tuple
(`incarnation_id`, `epoch`) and a request-result ledger. A promotion requires
an exact expected identity, a different successor incarnation, a strictly
higher epoch, a stable request ID, and a non-empty digest representing an
externally verified authorization record.

The initial authority tuple is persisted separately as the genesis identity.
On every open, the state and ordered promotion chain must reconstruct from that
genesis; an unledgered state change is rejected even when the promotion ledger
is empty. Before every promotion, the witness revalidates the genesis-to-current chain
inside the same `BEGIN IMMEDIATE` write transaction. This catches state or ledger
mutation that occurs after the witness instance was opened, before that mutation
can be extended into a new apparently valid chain. The identity update and
immutable promotion receipt are committed in one transaction. A retry with the same request ID and identical
payload returns the original receipt, including after process restart. Reuse
of the request ID with changed promotion contents fails closed. Two independent
SQLite connections racing from the same expected identity must yield one
winner. An injected ledger-insert failure verifies that the preceding state
update rolls back with the receipt insert.

## Limits and open work

- The supplied authorization digest is not signature-verified by this fixture.
- The promotion ledger and authority state share one SQLite file, filesystem,
  administrator, and backup/restore domain.
- A coherent rewrite or rollback of the complete database is not detected.
- SQLite WAL and `synchronous=FULL` are test settings, not proof of power-loss
  durability or storage-controller behavior.
- This is not multi-host consensus, cloud IAM, an external monotonic counter,
  provider reconciliation, or exactly-once delivery.
- Recovery after loss of the entire witness remains an operational protocol
  question. A real system needs a separately administered witness, an
  independently retained promotion root, strong recovery reads, and isolated
  restore/failover drills.

Do not wire this prototype to production dispatch or use it to authorize replay
of an unknown provider outcome. Unknown outcomes remain quarantined until an
independent authority and provider-specific reconciliation evidence exist.
