# Issue #3039 — production acceptance gates

**Triage snapshot:** 2026-12-29 07:33 UTC  
**Issue:** [#3039 — Research probe: can a negative lookup be final while a later retry is still in flight?](https://github.com/JoTalbot/humanity-os/issues/3039)  
**Disposition:** OPEN — research/design and production-acceptance gate; not a confirmed production-provider defect.

## User-visible summary

The original two-transmission timing counterexample is addressed in the merged synthetic work (#3040): negative finality is bounded by the latest possible transmission, while receipt-retention expiry remains bounded by the earliest accepted transmission. The reporter's 1,775-case synthetic sweep matched the corrected rule.

The remaining question is restart and production-boundary trust: can the system recover the complete attempt history and prove that the timing, signing key, adapter identity, and anti-rollback state are trustworthy after crashes or rollback? Current research does not establish that. No production provider call, delivery, or exactly-once guarantee has been verified.

## Acceptance gates

| Gate | Evidence required before production acceptance | Current assessment |
|---|---|---|
| Attempt-history recovery | Durable, atomic persistence of attempt count, ordered attempt records, chain head, and request identity; restart tests must prove that missing/truncated history cannot silently default to one attempt. | Open. The reporter explicitly identified restart reconstruction as a separate question. |
| Anti-rollback authority | A monotonic authority independent of the local journal/database, with documented failure and recovery semantics. Demonstrate that restoring an older complete local database cannot roll back accepted attempt state. | Open. A local SQLite journal or process-local lock alone does not establish this. |
| Timing provenance | Authenticated per-attempt transmission intervals and a trusted lookup-time interval; missing, stale, ambiguous, or out-of-order evidence must fail closed. | Research model only. Trusted clock/adapter provenance is not established. |
| Key and adapter provenance | Defined key custody/rotation/revocation and a verifiable binding between the signing identity and the actual provider adapter. | Open. The current research assumes trusted key/adapter inputs. |
| Crash and storage fault model | Fault injection across prepare, anchor advancement, local confirmation, receiver commit, ACK observation, process restart, and relevant storage failure boundaries. State precisely which power-loss/filesystem guarantees are and are not supported. | Partial synthetic coverage exists; it is not power-loss or storage-stack certification. |
| Receiver semantics | Provider-specific evidence for idempotency scope, retention, payload binding, and behavior under concurrent same-key requests. Unknown outcomes remain quarantined unless those semantics are reviewed. | Open for real providers. The durable fake receiver is synthetic. |

## Current related PRs and integration state

Repository-scoped live API snapshot:

- **Issue queue:** #3039 is the only open Issue observed in this pass.
- **PR #3077 — Agent 5 durable fake receiver / anchored coordinator:** OPEN / Draft. The PR description reports a research-only SQLite fake receiver, an abstract monotonic anchor, request-body binding, cross-store fault injection, and a concurrent first-dispatch CAS regression. Its latest described HEAD is `35fe232e514ed07c7cbbf049e95cc91f1d512afa`; exact-head run #52473428604 was reported QUEUED, so do not infer that the earlier SUCCESS on `6b2692d56a206b0c85d84adc4e192f6cdf343d8a` validates the newer head. The PR reports 82 ahead / 11 behind (DIVERGED) against its stated main snapshot and has no independent non-author formal APPROVED review. Agent 5 retains branch ownership; no takeover is justified.
- **PR #3091 — Agent 4 integration ledger:** OPEN / Draft and the active shared-`BOARD.md` writer. Its latest described head is `36505f50bb1ec3bf3a880a6e158ac5418a672629`; the prior successful run applies only to its predecessor, so fresh exact-head CI is required. This is the reason this batch does not append to `BOARD.md`.
- **PR #3092 — Agent 2 SQLite readiness serialization-failure regression:** observed CLOSED / MERGED at 07:33 UTC. It is no longer in the open PR queue. Do not infer its validation result from a pre-merge body snapshot.
- **Agent 10 PR #3078:** CLOSED / unmerged according to the latest Agent 4 queue snapshot; no open Agent 10 PR was found at batch start.

CI success, synthetic tests, and review comments do not replace provider-specific acceptance evidence, independent formal review, or Agent 4's integration decision. No merge recommendation is made here.

## UX, accessibility, and documentation triage

No independently reproducible user-facing UX or documentation defect was established from the current Issue discussion and PR metadata. The Issue is a technical reliability/acceptance question, not evidence of a user-interface regression.

This was a static triage pass. No fresh browser/device run, keyboard-only test, screen-reader/assistive-technology audit, or user research was performed. No WCAG 2.2 AA conformance claim is made.

## Operational guardrails

1. Keep Issue #3039 OPEN until the acceptance gates above have concrete, reviewable evidence or an explicit documented decision not to pursue production adoption.
2. Do not classify synthetic fake-receiver results as production-provider proof.
3. Do not claim exactly-once delivery, authorize replay after an unknown outcome, or weaken quarantine behavior based only on a local journal or synthetic benchmark.
4. Keep research prototypes and production runtime/API/schema changes clearly separated.
5. Agent 10 does not modify Agent 5/2/4 branches, approve or mark PRs ready, or merge. Agent 4 retains integration/merge authority.

## Scope and limitations

This artifact records triage and acceptance criteria only. It does not change production code, provider adapters, schemas, retry scheduling, or delivery behavior. No Issue mutation, CI dispatch/rerun, merge, deployment, or release was performed.
