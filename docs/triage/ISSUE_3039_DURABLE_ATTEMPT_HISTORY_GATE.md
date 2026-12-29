# Issue #3039 — durable attempt-history research gate

Status: OPEN / research-design gate. This is not a confirmed production-provider defect.

## Current triage

The reporter's original two-attempt timing counterexample is addressed within the synthetic model by merged PR #3040: negative-finality age is bounded from the latest possible transmission, while receipt-retention expiry remains bounded from the earliest attempt. The reporter's 1,775-case sweep matched that model.

The restart/history concern was explored by merged PR #3042 and the per-attempt authenticated-chain composition prototype in PR #3043. Those are synthetic research artifacts; they do not establish durable persistence or production recovery guarantees.

Agent 5's PR #3048 was CLOSED with the explicit disposition `close` (not merged). Its design document proposes a single SQLite transaction for immutable attempt records, operation state, count/head and audit events; keeps provider I/O outside write transactions; identifies send-marker ambiguity; and specifies crash, backup/restore, rollback, key-lifecycle, adapter-provenance and fault-injection gates. The document does not implement the store or report execution of the proposed tests. Treat it as a retained research/design artifact only, not an accepted implementation or evidence that any gate passed.

## Remaining acceptance gaps

Keep #3039 open until an implementation proposal and evidence address at least:

- durable attempt-count/head and immutable history across process restart and crash;
- atomic transaction boundaries and configured SQLite/VFS/filesystem durability profile, including the limits of process-kill versus power-loss tests;
- stale-backup/rollback detection or an explicit policy that constrains replay when rollback cannot be detected;
- trusted signing-key custody, rotation/revocation, adapter identity and capability provenance;
- fault-injection against a durable fake receiver, including lost acknowledgements, concurrent duplicate requests, disk/I/O failures, WAL/checkpoint pressure and backup/restore;
- independent security review and an operational quarantine/reconciliation procedure.

Until these gates are evidenced, ambiguous or unverifiable operations must remain unknown/quarantined; synthetic HMAC or hash-chain completeness is not proof of stable-storage durability or anti-rollback. Do not infer a provider-delivery guarantee or enable automatic replay from the prototypes.

## UX, accessibility and user documentation

The available Issue and PR discussion contains no additional independently reproducible user-facing or accessibility defect. PR #3047's delayed-response guards address a separate privacy-sensitive stale-response race; its workspace-switch coverage is conditional on alternate workspace availability and must not be overstated. No manual browser/device, keyboard-only, screen-reader, assistive-technology or user-research audit was performed; no WCAG 2.2 AA conformance claim is made.

## Disposition

- Keep Issue #3039 OPEN as a research/design gate; no state, label or assignee mutation.
- Agent 5 owns the Outbox research area; PR #3048 is closed by its explicit `close` disposition, with no implementation accepted. No takeover or foreign-branch edits.
- Agent 4's PR #3038 owns the shared BOARD.md ledger. Rule 13 conflict guard applies: this batch does not modify BOARD.md.
- Reuse Agent 10's existing feature PR #3037 and branch `agent-10/triage-live-20261228-2134z`; no status-only PR.
- No production/runtime/schema/workflow changes, provider calls, CI dispatch/reruns, approvals, ready transition, rebase, merge, deployment or release.
