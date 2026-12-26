# OD-011 research: scoped provider-processing consent envelope

**Status: research prototype only. No provider adapter, outbound traffic, API contract, or production authorization change.**

## Current boundary

The current answer flow requires the JSON boolean `allow_provider_processing: true` before a configured provider can receive the query and bounded local context. Omitted consent defaults to false; string/numeric lookalikes are rejected. The gateway has no provider by default, does not persist prompts/completions, and does not silently switch providers.

That is a useful opt-in gate, but a boolean by itself does not express or cryptographically bind the user's decision to the exact provider, model, purpose, workspace, principal, policy revision, data categories, or exact outbound payload. Those dimensions matter once provider configuration becomes user-selectable or multiple data classes can be sent.

## Threat model

| Threat | Required control |
|---|---|
| Provider/model silently changes after consent | Bind grant to provider and model identifiers; never fallback silently |
| Retrieved context grows or changes after consent | Bind to a digest of the exact canonical outbound payload, not merely the query |
| Reasoning graph is added after user consent | Enumerate data categories and bind exact payload digest |
| Consent is replayed in another workspace or by another principal | Bind workspace and principal; consume a one-time nonce transactionally |
| Old consent survives policy or privacy-setting changes | Bind immutable policy revision and expire short-lived grants |
| UI/API coerces `"true"`, `1`, or missing consent | Require an explicit server-recorded user action; reject coercion |
| Unknown field or future schema silently widens scope | Strict versioned schema; reject unknown/missing fields |
| Provider retention/training terms change | Bind a reviewed provider capability/terms revision and invalidate grants on change |

## Prototype contract

`benchmarks/prototype_provider_consent.py` validates a deliberately finite envelope:

- schema version;
- exact provider and model;
- purpose;
- workspace and principal;
- immutable policy revision;
- SHA-256 of the canonical payload to be transmitted;
- explicit data categories (`user_query`, `document_excerpt`, `reasoning_context`);
- explicit-action marker, issue/expiry timestamps and nonce.

The validator rejects unknown or missing fields, scope mismatch, duplicate/widened data categories, invalid digest/nonce, naive timestamps, future/expired grants and TTLs over 15 minutes. It returns stable deny reason codes. The focused tests are executable specifications, not production integration tests.

## Important design boundary

The prototype's boolean marker is **not proof of human consent**. A client-supplied JSON object can be forged. Production must create the grant only after an authenticated UI action, bind it server-side to the exact payload and active provider/terms revision, and protect it against tampering (for example, a server-side record or authenticated signature). A one-time nonce must be consumed atomically with the dispatch authorization decision. The provider call remains outside the database transaction; no network I/O inside a transaction.

Consent must be checked immediately before dispatch, after retrieval/context assembly and before any provider request. If the payload digest, provider, model, workspace, principal, policy revision, or data categories differ, abort without sending. A timeout after a request may have crossed the network boundary is an ambiguous provider outcome, not permission to replay.

## Open questions before production adoption

1. Does owner consent cover a single answer request only, or can a user save a provider-specific standing preference? Default recommendation: single-request grants until explicit owner policy says otherwise.
2. Which provider terms revision, retention period, training use, jurisdiction and subprocessor list must be displayed and bound?
3. Should the UI show a human-readable preview of the exact outbound data categories and byte/character counts before confirmation?
4. How are provider/model capability changes and terms revocation invalidated across in-flight requests?
5. What is the recovery behavior if the server records consent but crashes before dispatch? The grant must expire; it must not authorize an unrelated later request.

## Acceptance matrix

- Explicit action absent, false, string, numeric or null: deny.
- Provider, model, workspace, principal, purpose or policy revision mismatch: deny.
- Payload digest mismatch or malformed digest: deny.
- Extra/missing fields, unsupported version, duplicate or expanded data categories: deny.
- Expired, future-dated, naive-clock or overlong grant: deny.
- Replay nonce: production integration must reject atomically; the standalone probe does not implement nonce storage.
- Provider unavailable: return unavailable; never choose another provider.
- Consent valid but provider not configured: no outbound request; return unavailable.
- Consent valid but source changes after generation: discard answer under existing source-integrity check.

## Validation and scope

The focused pytest module is added but was not executed in this connector-backed batch. No benchmark, provider sandbox, external request, or live consent UX was exercised. The prototype is not wired into `/v1/answers` or `ModelGateway`. Only this research branch's prototype, tests, research note and `BOARD.md` are in scope. OD-011 remains open; this work does not settle legal, provider-terms, retention, or jurisdiction questions.
