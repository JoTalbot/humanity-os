# Accessibility target — WCAG 2.2 AA

## Adopted target

The project owner has approved **WCAG 2.2 Level AA** as the conformance target for HUMANITY ONE's user-facing web interface.

This target applies to all first-party screens, states, dialogs, forms, navigation, error and status feedback, and responsive layouts. Third-party browser PDF rendering is outside the application's control; the application must still provide accessible source metadata and a usable alternative path.

## Implementation requirements

- Use semantic landmarks, a logical heading hierarchy, native controls, programmatic labels, and accessible names.
- Ensure every workflow is operable by keyboard, with visible focus that is not obscured.
- Provide sufficient text and non-text contrast, including focus, borders, disabled states, and status indicators.
- Reflow at narrow viewport widths and support text zoom without loss of content or functionality.
- Associate field errors with inputs; announce asynchronous success, failure, and progress using appropriate live regions.
- Maintain minimum target size and spacing requirements from WCAG 2.2 AA; do not rely on color alone.
- Respect reduced-motion preferences and avoid flashing content.
- Ensure dialogs, menus, session controls, document viewers, and source navigation have correct focus behavior and keyboard operation.
- Provide accessible authentication, including password-manager and paste support; do not impose cognitive-function tests without an accessible alternative.
- Preserve accessible labels and structure when rendering document/source content; treat untrusted content as text.

## Verification plan

1. Automated axe-core or equivalent scan on all primary routes and important states.
2. Optional future coverage: keyboard-only walkthroughs of login, knowledge, document upload/search/source navigation, memory approval, and security/session management. If not performed in the current automated batch, record `skipped-owner-action`; this is not a release gate.
3. Optional future coverage: screen-reader spot checks with NVDA + Firefox and VoiceOver + Safari where available. If not performed, record `skipped-owner-action`; do not imply the checks passed.
4. Automated contrast, reflow/zoom, focus visibility, target-size, and error-identification checks where supported by the existing CI tooling; manual-only extensions are optional future coverage and may be marked `skipped-owner-action`.
5. Record each automated finding, severity, reproduction steps, and fix commit; rerun targeted automated checks after fixes. Keep incomplete results distinct from both passes and confirmed violations.

Automated checks alone do not prove WCAG conformance. Manual assistive-technology checks are optional future coverage, not a release gate under BOARD Rule 11. The target is adopted and must not be described as a completed conformance certification unless the available evidence supports that claim.

## Latest automated audit triage — 2026-12-22

The latest recorded axe browser audit evidence in the repository's workspace-isolation acceptance record (Issue #42) reports that the automated scan passed for login and the primary workspace tabs, with **two incomplete `aria-prohibited-attr` checks** remaining on Notes and Memory Review. These are unresolved manual-review items, not confirmed violations and not passing checks. The available evidence does not identify the exact DOM nodes or attributes, so this document deliberately does not infer a defect or prescribe a speculative code change.

| Surface | Audit result | Disposition | Required follow-up |
|---|---|---|---|
| Login and primary workspace tabs | Automated axe scan passed in the recorded audit | Recorded automated result only; not WCAG certification | Preserve the scan output and rerun against the exact release candidate |
| Notes | `aria-prohibited-attr` incomplete check | Incomplete; no confirmed violation and no pass | Automated rerun on the exact candidate; optional manual review is future coverage (`skipped-owner-action` if not performed) |
| Memory Review | `aria-prohibited-attr` incomplete check | Incomplete; no confirmed violation and no pass | Automated rerun on the exact candidate; optional manual review is future coverage (`skipped-owner-action` if not performed) |

### Resolution procedure for the two incomplete checks

1. Rerun the automated browser audit on the exact commit under review and retain the axe version, browser version, route/state, and raw result.
2. Preserve each `incomplete` result as `incomplete`: it is neither a pass nor a confirmed WCAG violation. Do not infer a DOM defect when the captured result does not identify the element/attribute evidence.
3. Keep the automated axe gate strict: confirmed violations remain failures and must be fixed with focused regression coverage; do not suppress `aria-prohibited-attr` globally or weaken the CI threshold.
4. If the automated result itself provides sufficient evidence for a deterministic fix, correct the component and add a focused automated regression test. Otherwise leave the item unresolved rather than guessing.
5. Manual DOM inspection, keyboard interaction, and screen-reader review are optional future coverage, not a required release step. If not carried out in this batch, record `skipped-owner-action`; do not represent the item as manually resolved.
6. Rerun axe on both affected surfaces and the full primary-route set. Record the exact commit, tool versions, raw result, and automated disposition for each item.

### Evidence and release wording

- The recorded audit evidence is an automated scan result, not a manual assistive-technology assessment.
- Track Notes and Memory Review as **automated audit follow-up: incomplete** until a later automated run changes the result. Optional manual-only follow-up may be recorded as `skipped-owner-action`; it does not block the batch.
- Do not describe the application as WCAG 2.2 AA conformant or certified based solely on automated results. The verification plan distinguishes automated evidence from optional future manual coverage.
- The referenced acceptance record is [Issue #42](https://github.com/JoTalbot/humanity-os/issues/42), which records the automated result and explicitly does not claim manual WCAG 2.2 AA certification.

