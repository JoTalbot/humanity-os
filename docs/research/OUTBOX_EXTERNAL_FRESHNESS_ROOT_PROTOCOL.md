# Outbox external freshness root — promotion and recovery protocol

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research design; no provider, hardware root, or production adapter selected.

## Decision

Treat the independent freshness root as the authority of record for both (a) the active anchor incarnation and (b) each operation's monotonic high-water tuple. A root that stores only a global promotion epoch is insufficient: it can detect replacement of an anchor incarnation, but it cannot detect an old per-operation generation restored inside the still-active incarnation.

The root is a separate failure domain, not another database deployed beside the journal. Its administrators, recovery credentials, backup custody, encryption keys, endpoint control, and audit retention must be outside the restore/control domain of the journal and candidate anchor.

## State model

The root has an immutable root identity and two related record families.

### Authority record

`(root_id, root_epoch, active_authority_id, active_authority_key_fingerprint, promotion_request_id, promotion_request_digest)`

- `root_id` identifies the configured freshness service and is pinned by the client through a trust bootstrap outside the candidate database.
- `root_epoch` increases strictly on every authority replacement; it is never initialized from a candidate snapshot.
- `active_authority_id` is a unique incarnation identifier, not a reusable endpoint name.
- Promotion request IDs resolve to immutable results for the entire recovery horizon.

### Per-operation high-water record

`(operation_id, authority_epoch, generation, attempt_count, chain_head, last_request_id)`

The operation scope must bind tenant/account, provider, region, endpoint, and side-effect scope. A root read returns the complete authoritative tuple. An advance is a conditional transition from the exact expected tuple to the exact next tuple and atomically writes a durable request-result record:

`request_id -> (canonical_digest, previous_tuple, next_tuple, committed_result)`

Same ID and same digest returns the original result after any later advances. Same ID with a different digest is equivocation. A missing or unverifiable result is uncertainty, never an unknown/new request.

The root must not rely on a local authority's cached high-water value, secondary index, asynchronous projection, or eventually consistent read for recovery decisions.

## Authority replacement protocol

Promotion is an administrative protocol distinct from ordinary operation CAS:

1. **Freeze.** Disable new dispatch and retries. Preserve the old authority endpoint and its records for forensic comparison; do not make it writable from the candidate.
2. **Read root.** Obtain the strongly consistent current root identity, epoch, active authority ID, and operation high-water records. If the root is unavailable or its identity cannot be authenticated, remain quarantined.
3. **Validate candidate.** Give the candidate a fresh, never-reused incarnation ID. Verify its retained chains and request-result ledgers against the root's operation tuples. A candidate behind the root is incomplete; a candidate ahead of the root is an unexplained write and is not auto-adopted. Reconcile every in-flight operation or keep it quarantined.
4. **Authorize.** Obtain an independently approved promotion authorization that binds the exact old root tuple, candidate incarnation/key fingerprint, snapshot identity, and a strictly higher proposed epoch. Authorization is not inferred from possession of candidate data.
5. **Commit root CAS.** Atomically compare the exact old authority tuple and persist the higher epoch, candidate identity, authorization digest, stable promotion request ID, and immutable result. A lost response is resolved by retrying that same ID or reading its durable result.
6. **Activate.** Only after the root confirms the committed promotion may clients accept the candidate incarnation. The candidate must prove possession of the bound key and present the root's committed activation receipt. Endpoint/DNS cutover is routing, not authority: changing an alias alone never promotes a database.
7. **Resume narrowly.** Reconcile operation tuples against the root before enabling each operation. Unknown, missing, stale, or contradictory state remains quarantined; do not recreate an empty operation or lower a high-water mark.

The root CAS is the linearization point for promotion. Candidate writes before that point are forbidden. After that point, the old incarnation must be fenced from advancing the same operation scope.

## Crash and uncertainty matrix

| Failure window | Durable facts | Recovery action |
| --- | --- | --- |
| Before freeze completes | Old authority remains active | Keep dispatch disabled until freeze is confirmed; do not promote |
| After freeze, before candidate validation | Root still names old authority | Resume validation or abort; old authority may be re-enabled only after exact root reconciliation |
| Candidate validated, before root CAS | Root still names old authority | Candidate remains inactive; retry authorization/CAS with the same promotion request ID |
| Root CAS commits, response is lost | Root names candidate at higher epoch | Resolve the same promotion request ID; never create a second promotion ID |
| Root CAS commits, before endpoint cutover | Root names candidate; old endpoint may still receive traffic | Reject old incarnation at clients and fence old credentials; complete cutover idempotently |
| Endpoint cutover, before operation reconciliation | Candidate is active but operations may be incomplete | Keep dispatch disabled per operation until exact high-water reconciliation succeeds |
| Candidate missing a root-retained operation/result | Root proves state existed but candidate cannot resolve it | Quarantine that operation; restore exact evidence or perform separately authorized recovery |
| Root unavailable during restart | Freshness cannot be established | No local fallback, no epoch-zero bootstrap, no receiver call |
| Old authority reappears after promotion | Its epoch/incarnation is stale | Reject all writes; never merge its state by choosing the larger local file |
| Root backup itself is restored | Root may have lost its own freshness history | Require a still-higher independent recovery root or declare the anti-rollback claim unavailable |

## Required invariants

1. **Root-before-write:** every operation advance is accepted by the root before any receiver call can occur.
2. **Exact tuple CAS:** authority incarnation, epoch, generation, attempt count, and chain head are compared together.
3. **Stable result identity:** a committed request ID is never forgotten or reinterpreted as new within the recovery horizon.
4. **No self-promotion:** a candidate cannot declare itself active based on its own snapshot, signature, or endpoint alias.
5. **No implicit repair:** disagreement is typed uncertainty and quarantine, not an automatic reset, merge, or rollback.
6. **Fencing:** only the root-selected incarnation can advance a scope; stale incarnations cannot race a newly promoted one.
7. **Operation-complete recovery:** global authority promotion does not authorize an operation whose local journal or request-result history is missing.
8. **Explicit root limit:** if the root and every independent recovery source are rolled back together, software cannot prove freshness. That is a declared trust boundary, not a condition solved by another colocated hash chain.

## Acceptance tests before a provider adapter

- Competing authority promotions from the same expected root tuple: exactly one wins; identical retry returns its receipt.
- Same promotion request ID with altered candidate identity or authorization: reject without changing root state.
- Candidate snapshot behind, ahead of, or missing a root operation tuple: quarantine before dispatch.
- Lost root CAS response and process restart: same request ID resolves the same committed receipt.
- Old authority attempts a post-promotion operation advance: fenced at the root.
- Endpoint alias points to a stale database: client rejects its incarnation despite successful network connection.
- Root unavailable, stale, replaced, or restored: no dispatch and no fallback.
- Root backup/restore drill: prove an independent higher-order recovery mechanism or explicitly suspend anti-rollback claims.
- Verify IAM, backup custody, KMS/key custody, DNS, identity federation, and break-glass separation with the exact configured account/project.

A fake or emulator can validate state-machine behavior only. Production acceptance additionally requires sandbox fault injection against the configured provider, IAM roles, backup policies, recovery runbooks, and endpoint routing.

## Scope and non-claims

This protocol is a design refinement, not an implementation or provider selection. It does not prove that DynamoDB, Spanner, a hardware counter, or any other candidate supplies the required independent administrative and recovery boundary. It does not provide provider idempotency, remote delivery semantics, or exactly-once effects. If the independent root cannot be operated and recovered outside the primary restore domain, the safe result remains quarantine.
