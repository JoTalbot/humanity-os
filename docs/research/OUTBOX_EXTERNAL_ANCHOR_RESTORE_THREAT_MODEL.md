# External monotonic anchor — restore and control-plane threat model

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research decision record; no cloud provider or production adapter selected.

## Finding

A strongly consistent transactional store is necessary for an anchor, but it is not sufficient for anti-rollback. The property depends on the entire recovery and administration path: who can restore or replace the anchor, which backup can be selected, whether a restored copy can be promoted under the production identity, and whether the application can distinguish the original authority from a stale replacement.

The local stale-journal experiment establishes only this narrow result: a stale journal is detected when a newer anchor survives independently. It does not establish that a cloud anchor survives a coordinated restore, account compromise, region recovery, or operator action.

## Provider primitive review (documentation checked 2026-12-29)

### DynamoDB candidate

- Conditional writes evaluate conditions against the most recently updated version of the item. This is suitable for an expected-generation/count/head compare-and-swap.
- Strongly consistent reads are available for tables and local secondary indexes, but not for global secondary indexes or streams. Recovery and CAS decisions must not depend on a GSI or stream projection.
- DynamoDB point-in-time and on-demand restore create a new table. This avoids overwriting the source table, but does not by itself prevent an operator from redirecting the application to the restored table.
- Restore does not carry all control-plane configuration into the restored table. AWS documents that IAM policies, tags, streams, TTL, autoscaling, alarms, and PITR settings need separate handling. Therefore a restore runbook can accidentally change the authority's security/recovery posture even when the data image is valid.

### Spanner candidate

- Default serializable read-write transactions are atomic and externally consistent. This is a strong basis for a transactional read/compare/write of an anchor tuple.
- Spanner PITR and backups intentionally support recovery to an earlier database version. Backups are normally associated with the source instance, regions, and project; copying to another project/region is a separate operation.
- Consequently, serializability protects concurrent transactions, not against an authorized operator promoting an old restored database as the new authority. IAM separation, promotion controls, and a monotonic identity outside the restore domain are still required.

These documented primitives support prototyping only. They are not an endorsement, deployment choice, or evidence that a particular account configuration is safe.

## Threat model

The anchor must resist at least these distinct events:

1. **Journal-only rollback:** local SQLite is restored to a generation older than the live anchor. Expected behavior: reject before any receiver call.
2. **Anchor-only rollback:** the authority is restored to an older generation while the journal remains newer. Expected behavior: detect authority identity/generation regression and quarantine; never lower the journal to match.
3. **Coordinated rollback:** journal and anchor are both restored to a mutually consistent old snapshot. A local HMAC chain cannot detect this if its key and all authenticated state are restored together. Expected behavior: an independent witness or separately retained monotonic epoch detects the rollback; absent that witness, dispatch remains disabled.
4. **Authority replacement:** a stale restored table/database is promoted behind the same application endpoint or alias. Expected behavior: pin a non-restorable authority incarnation and require an out-of-band signed promotion record with a strictly increasing epoch.
5. **Read-path downgrade:** a recovery path reads an eventually consistent replica, secondary index, stream, or stale cache. Expected behavior: use only documented strongly consistent reads for the authoritative key; unknown read semantics fail closed.
6. **Credential/control-plane compromise:** one principal can both write the anchor and restore/promote its history. Expected behavior: separate duties and administrative principals; restore/promotion requires independent approval and immutable audit evidence.
7. **Lost CAS response:** the authority commits but the client loses the response. Expected behavior: retry the same stable request ID; read back and verify the exact committed tuple. Never issue a new attempt ID merely because the response was lost.
8. **Authority outage or uncertainty:** the service is unavailable, identity cannot be verified, or recovery state is incomplete. Expected behavior: quarantine; no fallback to local-only operation.

## Required authority record and protocol

The authority item/row should bind:

- immutable operation ID, provider/account/region/endpoint/side-effect scope fingerprint;
- authority incarnation ID and monotonic administrative epoch;
- operation generation, attempt count, authenticated journal-chain head;
- stable CAS request ID and the exact prior/next tuple;
- committed result sufficient to resolve a lost response;
- creation/commit time for audit only (wall-clock time is not a substitute for generation ordering).

A successful advance is a conditional transition from the exact expected tuple (incarnation, epoch, generation, attempt_count, chain_head) to the exact next tuple. The request ID must be idempotent: a replay with the same ID and same payload returns the original result; reuse with a different payload is rejected. Reads used after timeout/recovery must be authoritative, not eventually consistent.

A restored authority with a lower generation, lower epoch, unknown incarnation, or missing request-result record is not repaired by guessing. It enters quarantine. The system must not silently create a fresh empty authority for an existing operation.

## Acceptance matrix before any production adapter

| Test / drill | Fault injected | Required result |
| --- | --- | --- |
| Conditional race | Two coordinators advance from the same expected tuple | Exactly one transition commits; loser reads and verifies the winning result |
| Lost response | Commit succeeds, response is dropped | Same request ID resolves to the same committed tuple; no second attempt |
| Journal restore | Restore journal behind live authority | Fail closed before receiver invocation |
| Authority restore | Restore authority behind journal | Fail closed; no automatic authority reset |
| Coordinated restore | Restore journal and authority from the same stale snapshot | Independent witness detects lower epoch/incarnation or dispatch remains administratively disabled |
| Authority replacement | Promote a restored copy behind production alias | Promotion blocked without independently approved, monotonic epoch change |
| Replica downgrade | Route recovery read through stale index/replica/cache | Test must prove such a route is impossible or fail closed |
| IAM separation | Application identity attempts backup restore, table replacement, or policy change | Denied and audited |
| Break-glass recovery | Recovery operators restore authority | Two-person approval, immutable audit record, epoch advance from a separate witness |
| Backup drill | Restore in an isolated environment and inspect policies/settings | Explicitly verify IAM, encryption, logging, retention, PITR, network policy, and application endpoint pinning |
| Retention/expiry | Authority idempotency record expires before retry window closes | No new request ID; operation remains quarantined |
| Key rotation | Rotate signing keys while attempts are pending | Old records remain verifiable; unknown key state fails closed |

A test passing against an emulator or local fake validates protocol code only. Cloud acceptance requires sandbox fault injection against the exact configured account/project, region, IAM roles, backup policy, restore workflow, and application routing.

## Decision and next research gate

Do not choose DynamoDB or Spanner based on transaction semantics alone. First define an independent witness/promotion mechanism and an operator recovery model. The witness must not share the same backup, administrator, or credential failure domain as the primary anchor. If that requirement cannot be demonstrated, the system cannot claim anti-rollback and must keep ambiguous operations quarantined.

Next prototype should implement a provider-neutral authority interface with:
- read_authoritative(operation_id);
- advance(expected_tuple, next_tuple, stable_request_id);
- resolve_request(stable_request_id);
- get_authority_incarnation().

The interface must return typed uncertainty/conflict/identity-regression outcomes, not booleans. A fake implementation should test the acceptance matrix before any cloud SDK or production integration is added.

## References

- AWS DynamoDB conditional writes and item semantics: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/WorkingWithItems.html
- AWS DynamoDB read consistency (including LSI/GSI/stream limitations): https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.ReadConsistency.html
- AWS DynamoDB backup and restore behavior: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Backup-and-Restore.html
- AWS DynamoDB PITR restore creates a new table: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/PointInTimeRecovery.Tutorial.html
- Spanner transactions and serializable read-write semantics: https://docs.cloud.google.com/spanner/docs/transactions
- Spanner external consistency: https://docs.cloud.google.com/spanner/docs/true-time-external-consistency
- Spanner PITR: https://docs.cloud.google.com/spanner/docs/pitr
- Spanner backups and restore scope: https://docs.cloud.google.com/spanner/docs/backup


## Provider primitive verification — 2026-12-29

This check narrows, but does not select, the provider candidates:

- **DynamoDB transaction idempotency is time-bounded.** AWS documents that `TransactWriteItems.ClientRequestToken` makes identical retries idempotent for 10 minutes after the first request completes; after that, the same token is treated as a new request. Parameter changes under the same token during the window are rejected. Therefore this token is useful for short retry ambiguity, but cannot replace a durable request-result ledger for long-lived recovery or restore reconciliation. Conditional writes against the same updated attribute can provide idempotent compare-and-set behavior, but still do not establish an independent restore witness.
- **Spanner gives strong transactional ordering, not an external promotion root.** Its default serializable read-write transactions provide atomic serializable/external consistency; strong reads observe transactions committed before the read begins. These guarantees can support a monotonic authority primitive while the service and authority incarnation remain trusted. They do not by themselves prove that an operator cannot restore or promote an older authority incarnation, nor do they define the independent administrative root required by this threat model.
- **Design consequence:** provider adapters must expose (1) conditional monotonic advance, (2) durable stable request-ID result lookup beyond a short provider idempotency window, (3) strongly consistent recovery reads, and (4) an authority-incarnation/promotion mechanism controlled outside the provider database's restore administrators. If any guarantee is unavailable or cannot be tested, dispatch remains quarantined.

Primary documentation:
- AWS DynamoDB transaction idempotency and token lifetime: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis.html
- AWS conditional-write semantics: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/WorkingWithItems.html
- Spanner transaction isolation and serializable transactions: https://docs.cloud.google.com/spanner/docs/transactions
- Spanner strong-read consistency: https://docs.cloud.google.com/spanner/docs/reads
