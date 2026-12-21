# Accessibility audit review — WCAG 2.2 A/AA

## Purpose and decision boundary

This is an evidence review of the repository's current automated accessibility audit and the previously recorded findings. It is not a manual conformance audit or certification. The owner explicitly cancelled manual WCAG verification as a release requirement; this record does not reinstate it.

## Latest automated evidence inspected

- Exact-head GitHub Actions CI for PR #679: HEAD `9cc3f0eddb83cba816a58c86804ece6eab9001ce`, run #3350 / run ID `50748038416`, completed 2026-12-21.
- The `WCAG 2.2 A/AA browser audit` job step completed with SUCCESS (step 13 of 13). The overall quality job also passed.
- The audit script exits non-zero when axe reports violations or its single visible-focus assertion fails. Therefore a successful step is evidence that no axe violation was returned and the tested focus assertion passed for that run.
- The script logs axe `incomplete` rule IDs, but does not fail the job for incomplete results. The step conclusion alone must not be interpreted as proof that incomplete checks were empty.
- The latest explicit zero-violation, zero-incomplete evidence previously recorded in `docs/REPOSITORY_STATUS.md` is CI run #47576389632 (2026-12-06). The current run's job summary does not expose the detailed axe JSON in the GitHub check summary.

## Findings and disposition

| Finding / coverage area | Evidence | Disposition |
| --- | --- | --- |
| Historical hidden-field `aria-prohibited-attr` issue | `docs/REPOSITORY_STATUS.md` records removal of the invalid ARIA attribute and exclusion of `input[type=hidden]` from interactive-control naming checks. | Previously corrected; no current CI failure observed. |
| Axe scan of primary screens | `scripts/accessibility_audit.mjs` scans login, overview, notes, documents, memory review, agents, and security with WCAG 2.2 A/AA tags. | Automated coverage retained; latest run succeeded. |
| Keyboard operation and focus | The script performs one Tab press and checks that the active element has an outline or box shadow. | Narrow smoke assertion only; it does not establish complete keyboard operability, focus order, focus-not-obscured, or dialog/menu focus management. |
| Contrast, text zoom/reflow, target size/spacing, reduced motion | Not directly measured by the current script. | Not verified by this automated run. |
| Screen-reader semantics and announcements | Axe provides partial static checks; no NVDA/Firefox or VoiceOver/Safari walkthrough is automated. | Not verified by this automated run. |

No new reproducible WCAG violation is evidenced by the latest successful automated run reviewed here. The coverage gaps above are explicit limitations, not confirmed user-facing defects.

## Audit implementation notes

The current browser audit:
- uses axe-core and the WCAG 2.0/2.1 A/AA plus WCAG 2.2 AA tag sets;
- visits the login page and each primary workspace tab at a single 1280×900 viewport;
- records violation IDs, impact, selectors, and failure summaries;
- prints incomplete rule IDs without treating them as CI failures;
- checks only one post-navigation Tab target for a visible outline or box shadow.

Keep the incomplete results visible in CI logs. Do not silently convert incomplete checks into passes or describe the audit as complete conformance validation.

## Maintainer guidance

1. Keep the automated axe/browser step in both CI and release workflows.
2. When an axe violation appears, preserve the failing rule ID, impact, affected selector, and reproduction state; fix the UI rather than suppressing the rule without documented justification.
3. If future product work changes dialogs, forms, navigation, or responsive behavior, add focused browser assertions for the affected state.
4. Treat the owner-approved deferral of manual WCAG verification as a release-policy decision, not evidence that the untested areas conform.
5. Do not claim WCAG 2.2 AA certification or complete conformance from a green automated CI run.
