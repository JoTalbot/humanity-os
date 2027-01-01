# Coordinated rollback boundary for the Outbox witness

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research-only threat-model result. This note defines a limit of the current fake witness; it does not claim production anti-rollback.

## Result

If an attacker or recovery operator can restore **every source of monotonic evidence** to one mutually consistent historical snapshot, software running only on those restored sources cannot distinguish that state from the genuine historical state.

For this Outbox design, the relevant set is larger than the journal and witness databases:

- primary attempt journal and its signing-key/configuration state;
- external witness state and its durable request-result ledger;
- authority-promotion epoch/root and its signing or counter state;
- authority-incarnation registry, endpoint/routing configuration, and trust pins;
- any audit or backup catalog that the recovery procedure treats as authoritative.

If all of these are rolled back together, local HMAC chains, hash-linked rows, CAS generations, and request-result ledgers can all verify successfully against the restored history. They prove internal consistency, not freshness relative to a state that no longer exists in the restored failure domain.

This is an indistinguishability boundary, not an implementation bug that can be repaired by adding another hash column or another database in the same administrative restore domain.

## Minimal indistinguishability argument

Let the complete verifier-visible state at time t be S(t), and let V be any deterministic or randomized verifier whose inputs are limited to that state and local software/configuration also restored with it.

1. A valid historical state S0 passed V before later transitions occurred.
2. The system advances to S1, where generation and authority epoch are greater than in S0.
3. The adversary restores every verifier-visible component to the exact mutually consistent S0 snapshot, including any local keys, trust pins, and endpoint metadata needed to validate it.
4. V receives the same inputs it received when S0 was genuinely current. Therefore V has no evidence that S1 ever existed and cannot soundly distinguish the rollback from a legitimate restart at S0.

A cryptographic signature does not change the result if the verification key and all signed history are restored together and no external freshness input survives. A separate database does not change the result if its restore administrators, backup vault, credentials, or promotion controls can restore it to the same old point.

## Required external freshness root

To make a narrower anti-rollback claim, at least one freshness source must survive every rollback set in scope. It must be outside the control and restore domains of the journal, witness, and promotion authority.

Minimum properties:

1. **Non-decreasing state:** a hardware-backed monotonic counter, independently administered append-only transparency service, or equivalent authority that cannot be reset by the principals able to restore the data stores.
2. **Independent recovery identity:** separate IAM / break-glass roles, credentials, backup custody, key administration, and endpoint-promotion controls.
3. **Fresh authenticated reads:** recovery must obtain a strongly consistent, authenticated current incarnation/epoch before enabling writes or dispatch.
4. **No epoch-zero bootstrap:** missing, stale, replaced, or unreachable root means quarantine; never initialize a replacement at a lower epoch.
5. **Audited promotion:** authority replacement requires a strictly increasing epoch committed to the external root before endpoint cutover, with independently retained approval/audit evidence.
6. **Scope-complete reconciliation:** every in-flight operation must reconcile its journal tuple and request result against the external high-water mark. A root tuple alone cannot recreate a missing signed attempt record.
7. **Explicit residual threat:** compromise or rollback of the external freshness root remains outside the claim unless another independent root survives it.

A second cloud account is not sufficient by label alone. The deployment review must prove separation of organization administrators, identity federation, recovery credentials, backup vaults, encryption-key custodians, audit retention, DNS/endpoint control, and incident-response break-glass paths.

## Fault-injection matrix

| Restored components | Expected result | What the test demonstrates |
| --- | --- | --- |
| Journal only | Witness is ahead; quarantine before receiver call | Existing local rollback protection |
| Journal + primary endpoint | Witness incarnation / generation mismatch; quarantine | Stale primary cannot self-authorize |
| Journal + witness | External promotion root is ahead; quarantine | Independent root detects two-store rollback |
| Journal + witness + promotion database, but external root survives | External root is ahead; quarantine | Root is outside the three-store rollback set |
| Journal + witness + promotion root + local keys/config/endpoint | **No software-only detection is possible** if all are restored to one valid old snapshot | The declared impossibility boundary |
| External root unavailable or freshness cannot be proven | Quarantine; no local fallback | Fail-closed availability behavior |
| External root replaced/restored | Require proof from a still-higher independent root; otherwise quarantine | No self-certified root reset |
| Promotion response lost after commit | Resolve the same stable promotion request ID from the external root | Idempotent administrative uncertainty handling |
| Candidate journal is behind external root | Restore the exact authenticated records or quarantine | A high-water tuple cannot synthesize missing history |

The fifth row is intentionally **not** a passing safety test. A test harness may demonstrate that the restored system accepts a self-consistent old image, but that outcome documents why the architecture needs an external freshness root; it must not be reported as anti-rollback coverage.

## Acceptance gates before any production claim

- Draw a concrete failure-domain graph for all data, keys, identities, backups, logs, routing, and promotion controls.
- Identify the exact external freshness primitive and verify its consistency, retention, administrative, and recovery semantics from primary provider documentation.
- Demonstrate that every principal able to restore the journal/witness/promotion stores cannot reset or replace the external root.
- Run restore drills for each row above, including whole-account / organization-level recovery exercises where permitted.
- Prove stale or unavailable root blocks dispatch before any provider call.
- Prove promotion commit, response loss, retry, and endpoint cutover are idempotent and auditable.
- Obtain independent security review of the actual configured IAM and recovery workflows.
- Keep provider idempotency retention and reconciliation as separate gates; external freshness does not provide exactly-once delivery.

## Consequence for the current prototype

The SQLite fake witness validates local atomic CAS, retained request-result consistency, and selected partial-corruption cases. It shares a local SQLite failure domain and is not a monotonic root. The in-memory anchor and locally stored promotion metadata cannot survive a process restart or coordinated restore. Therefore the prototype must continue to reject unknown histories and must not authorize multi-attempt replay or production dispatch.

The next useful implementation step is an adapter contract and fault-injection harness for a specifically selected external freshness root—not another colocated SQLite database. Provider selection must wait until the deployment's administrative and restore boundaries are known.
