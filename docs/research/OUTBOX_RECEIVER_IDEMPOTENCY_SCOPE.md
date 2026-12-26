# Receiver idempotency: account and tenant scope

Status: synthetic research only. The probe uses two disposable SQLite files and does not contact a provider.

## Question

Can an idempotency key or receipt from one provider account or tenant be mistaken for evidence about another operation?

## Model

The receiver uniqueness boundary is the tuple:

`(provider, provider_account, tenant, idempotency_key)`

The canonical envelope digest binds that scope to destination, operation type, schema version, and payload. Exact duplicate acceptance returns the original receipt. Reuse of the same scoped key with a different envelope is rejected. The sender stores the same scope and digest, and recovery performs an exact-scope lookup before reconciling the original operation.

The probe deliberately uses identical idempotency-key text across tenants and provider accounts. These are distinct receiver records, not collisions. It also binds destination/action/schema version into the digest so a key cannot be reused to authorize a semantically different request.

## Required production acceptance

For each real provider adapter and account model:

- prove whether idempotency keys are global, account-scoped, tenant-scoped, or destination-scoped;
- test identical key strings across two provider accounts and two tenants;
- test same-scope key reuse with changed destination, operation type, schema version, or payload;
- prove lookup authorization cannot cross account or tenant boundaries;
- prove lookup returns a stable receipt and payload identity under replication lag and retry;
- verify retention exceeds the maximum reconciliation horizon;
- ensure absent, stale, unauthorized, or unavailable lookup never converts `unknown` to `pending` and never triggers automatic replay.

The synthetic database constraints do not establish the provider's actual key namespace, authentication, consistency, or retention. Do not infer production safety from this probe. T2 remains BLOCKED until implementation-level real-store and provider-specific sandbox acceptance, independent review, and explicit owner authorization.
