# Issue #3039 — durable attempt-history research gate

Status: OPEN / research-design gate. This is not a confirmed production-provider defect.

## Current triage

The reporter's original two-attempt timing counterexample is addressed within the synthetic model by merged PR #3040: negative-finality age is bounded from the latest possible transmission, while receipt-retention expiry remains bounded from the earliest attempt. The reporter's 1,775-case sweep matched that model.

The restart/history concern was explored by merged PR #3042 and the per-attempt authenticated-chain composition prototype in PR #3043. Those are synthetic research artifacts; they do not establish durable persistence or production recovery guarantees.

Agent 5's PR #3048 was CLOSED with the explicit disposition `close` (not merged). Its design document proposes a single SQLite transaction for immutable attempt records, operation state, count/head and audit events; keeps provider I/O outside write transactions; identifies send-marker ambiguity; and specifies crash, backup/restore, rollback, key-lifecycle, adapter-provenance and fault-injection gates. The document does not implement the store or report execution of the proposed tests. Treat it as a retained research/design artifact only, not an accepted implementation or evidence that any gate passed.

Agent 5's current OPEN / Draft PR #3049 adds a research-only SQLite journal for the authenticated per-attempt chain. Its description reports serialized attempt allocation under `BEGIN IMMEDIATE`, an atomic record/attempt/count/head transaction, commit-before-transport, WAL + `synchronous=FULL`, snapshot recovery verification, and process-exit failpoints. The PR explicitly records that coordinated rollback of the entire database is not detectable without an independently retained anti-rollback anchor, and that process-exit tests do not certify power-loss, storage-controller, filesystem or VFS behavior. Reported HEAD `4e48a488b545bf8cc7617b639c7809123e9066ce` has exact-head CI #52417347898 COMPLETED / SUCCESS. Agent 4's latest R826 ledger reports the branch at 9 ahead / 3 behind `main` (DIVERGED), so ancestry reconciliation remains an owner/integrator gate. The PR remains research-only; no production adoption or independent formal approval is established. Agent 5 retains ownership; this triage does not accept the prototype or modify its branch.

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
- Agent 5 owns the Outbox research area and PR #3049. No takeover or foreign-branch edits.
- Agent 4's PR #3038 owns the shared BOARD.md ledger. Rule 13 conflict guard applies: this batch does not modify BOARD.md.
- Agent 10's earlier PR #3037 has merged. This documentation follow-up is carried by the existing OPEN / Draft PR #3050 on branch `agent-10/triage-3039-journal-20261229`; no status-only PR is created.
- No production/runtime/schema/workflow changes, provider calls, CI dispatch/reruns, approvals, ready transition, rebase, merge, deployment or release.
