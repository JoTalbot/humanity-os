# Reference Architecture 0.1

## Goals
Local-first personal experience; replaceable models, databases, runtimes, and hosting; explicit trust boundaries; interoperable versioned contracts; auditability without centralising personal data; graceful partial-connectivity operation.

## Logical planes
1. **Experience:** web/mobile clients, accessibility, consent and permission controls.
2. **Personal:** private workspace, memory, document ingestion, local search, personal agents, export and deletion.
3. **Intelligence:** model gateway, agent runtime, planner, tool registry, policy enforcement, evaluation and human approval.
4. **Knowledge:** versioned knowledge objects, evidence, provenance, search and conflict records.
5. **Federation:** node identity, signed exchange envelopes, replication policy, trust and revocation.
6. **Core:** identity, authorisation, event journal, schema registry, audit, policy and key-management interfaces.

## Trust boundaries
Client ↔ personal service; personal service ↔ model provider; agent runtime ↔ tools; personal node ↔ remote node; private ↔ public knowledge; administrative plane ↔ user-data plane. Each boundary authenticates, authorises, validates and records security-relevant actions.

## Request lifecycle
User request → data classification → bounded plan → scoped tool permission → human approval for consequential actions → execution → validation → provenance record → user inspection.

## Deployment profiles
Single-user local; personal server; institution with tenant isolation; federation node exchanging only explicitly shared objects.

## Replaceability
Dependencies sit behind versioned adapters. Export uses documented formats. No vendor-specific identifier is the only durable identifier.

## Technology candidates, not mandates
Python for iteration; Rust for selected critical components; HTTP/OpenAPI; PostgreSQL initially; replaceable lexical/vector search; OCI containers; responsive web UI.

## Architecture invariants
Local-first personal data; provider-neutral models; auditable security events; opt-in federation; no autonomous permission escalation or constitutional changes.


## Current workspace-isolation contract — 2026-12-17

- Workspace membership and resource visibility are separate checks. A workspace Owner/Admin does not inherit access to another human's `personal_private` resource merely by holding a workspace role.
- Agent lifecycle events inherit the visibility boundary of their parent run. System-authored completion/recovery events are metadata for the initiating run, not independently shareable records.
- Portable export must validate the initiating human principal against private authorship; portable import must rebuild local authorship for the destination owner rather than importing source-local identity IDs.
- Every API route/method under `/v1/*` must be explicitly classified in the capability registry. Duplicate route/method registrations are a validation failure.
- Collaborative `/v1/*` access remains disabled until the complete store, route, nested-resource, role/status, session, background-work, and import/export acceptance matrix passes on exact heads. The current implementation remains loopback-only and local-first.
