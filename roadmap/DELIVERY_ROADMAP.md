# Delivery Roadmap

## 0 — Foundation
Deliver constitution draft, architecture, data model, agent contract, threat model, governance, product spec and acceptance criteria. Exit: consistency review complete; open decisions recorded.

## 1 — Personal Core
Implement private workspace, identity, authorisation, event history, storage adapters, versioned full-workspace export, verified deletion, backup and restore. Exit: export coverage and secret exclusion verified; deletion requires an explicit offline confirmation and a verified safety backup; restore demonstrated.

## 2 — HUMANITY ONE
Implement provider-neutral model gateway, document ingestion, source-aware search, provenance, explicit memory, responsive UI and local deployment. Local text/Markdown ingestion, chunk-level lexical retrieval, bounded source-grounded context preparation, provenance-only citation validation, provider-backed answer synthesis with explicit per-request consent, evidence-aware reasoning context, an explicit owner-approved memory API, and a responsive local workspace UI now exist. PDF/DOCX/OCR, semantic retrieval/reranking, semantic citation-support assessment, and a dedicated memory review workflow remain open. Exit: primary journey works end-to-end; no model provider receives data without explicit configuration and user disclosure.

## 3 — Agent Runtime
Implement bounded lifecycle, capabilities, approvals, tool adapters, quotas, cancellation and audit. Exit: tests prove agents cannot exceed permissions.

## 4 — Release hardening
Complete focused engineering review, privacy and accessibility evaluation, dependency/build validation, documentation review, and the milestone-based RC test campaign. Exit: documented limitations, no unresolved release-blocking defect, reproducible automated build/validation evidence, and an explicit owner decision on deferred operational acceptance. Manual operator acceptance is currently deferred and is not a development gate. A separate independent security review is not part of this delivery plan.

## 5 — Public 0.1
Publish source, specs, reproducible build, deployment/operator guides, known limitations and contribution process. Exit: an independent developer can install, operate and extend the system.

## Post-0.1 delivery sequence

- **0.2 — HUMANITY ONE usability and knowledge workflows:** complete cursor-based browsing across the knowledge workspace; add practical record editing and immutable history navigation; improve memory review and source inspection; keep provider use opt-in and local-first.
- **0.3 — Collaborative workspaces:** define multi-owner identity, roles, tenancy boundaries, shared knowledge visibility, and accountable approvals before implementation.
- **0.4 — Agent collaboration:** introduce explicitly approved multi-step plans, bounded execution graphs, per-step audit, cancellation, quotas, and human checkpoints. No autonomous external side effects by default.
- **0.5 — Opt-in federation prototype:** interoperable exchange with explicit consent, provenance preservation, revocation, and anti-capture safeguards.
- **1.0 — Mature open infrastructure:** only after independent implementations and governance/security maturity.

The 0.2 usability increment now includes server-cursor pagination for Notes, memory proposals, and the approved memory library, alongside record editing, immutable history, and lifecycle filters. The 0.1 release remains a completed milestone; later roadmap items are not implied to be implemented.

## Delivery discipline
Work in coherent milestone batches. Run targeted checks during development and the configured integration, migration, recovery and security-related engineering checks at the release-candidate milestone. Never claim a test passed unless executed and recorded.

## 0.2 validation — 2026-12-06

- Memory proposal and approved-memory library now use server-side keyset pagination, independent previous/next navigation, status-filter reset, and an exact pending-proposal count.
- Automated CI run [#47576389632](https://github.com/JoTalbot/humanity-os/actions/runs/47576389632) passed on commit `7fffbd9b0cdeeaee74c83c659d04559c8f9b9d42`, including lint, JavaScript syntax, pytest, dependency audit, wheel/sdist build, package verification, clean-environment smoke test, and automated axe WCAG 2.2 A/AA browser audit.
- Manual WCAG verification, independent security review, clean-machine restore/crash-recovery exercise, and representative real-world OCR evaluation remain deferred by explicit owner decision.

## 0.3 architecture baseline — 2026-12-06

- Added [Collaborative Workspaces architecture proposal](COLLABORATIVE_WORKSPACES.md) and the [workspace migration inventory](WORKSPACE_MIGRATION_INVENTORY.md), mapping the actual authentication boundary, 18 portable domain tables, route families, relationship constraints, and migration hazards.
- It defines principal/workspace/membership boundaries, conservative roles and visibility, authorization invariants, an additive migration from the single-owner personal workspace, and the staged delivery slices.
- This is a design baseline only. Multi-user identity, tenant-scoped authorization, invitations, and collaborative UI are not implemented yet.
- Five product decisions are explicitly listed for owner approval before implementation. The conservative defaults are recommendations, not silently adopted policy.
- The implementation inventory confirms that current sessions have no principal ID, the bearer token is shared, stores initialize schemas independently, and all knowledge/document/memory/agent/claim/evidence/reasoning routes need tenant scoping. No 0.3 runtime schema change has been made yet.
