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
2. Keyboard-only walkthrough of login, knowledge, document upload/search/source navigation, memory approval, and security/session management.
3. Screen-reader spot checks with NVDA + Firefox and VoiceOver + Safari where available.
4. Contrast, reflow/zoom, focus visibility, target-size, and error-identification checks.
5. Record each finding, severity, reproduction steps, owner, and fix commit; rerun targeted checks after fixes.

Automated checks alone do not prove WCAG conformance. A formal assistive-technology audit remains a release validation task; the target itself is adopted and must not be described as a completed conformance certification until evidence exists.

## Latest automated audit triage — 2026-12-22

The latest recorded axe browser audit evidence in the repository's workspace-isolation acceptance record (Issue #42) reports that the automated scan passed for login and the primary workspace tabs, with **two incomplete `aria-prohibited-attr` checks** remaining on Notes and Memory Review. These are unresolved manual-review items, not confirmed violations and not passing checks. The available evidence does not identify the exact DOM nodes or attributes, so this document deliberately does not infer a defect or prescribe a speculative code change.

| Surface | Audit result | Disposition | Required follow-up |
|---|---|---|---|
| Login and primary workspace tabs | Automated axe scan passed in the recorded audit | Recorded automated result only; not WCAG certification | Preserve the scan output and rerun against the exact release candidate |
| Notes | `aria-prohibited-attr` incomplete check | Open; manual inspection required | Inspect each flagged element's native element, computed role, and ARIA attributes; confirm the attribute is permitted for that role and state |
| Memory Review | `aria-prohibited-attr` incomplete check | Open; manual inspection required | Apply the same element/role/attribute review and verify the accessible name, state, and keyboard interaction |

### Resolution procedure for the two incomplete checks

1. Run the browser audit on the exact commit under review and retain the axe version, browser version, route/state, and raw result.
2. For each incomplete item, inspect the flagged element in the rendered DOM. Record its selector or stable component identifier, native HTML element, computed accessibility role, relevant ARIA attributes, and the user-visible state that produced the result.
3. Check each attribute against the WAI-ARIA role's permitted attributes and the element's actual state. Prefer native HTML semantics; remove unsupported or redundant ARIA rather than suppressing the rule.
4. Verify the affected control with keyboard-only interaction and a screen reader. Confirm its name, role, value/state, focus order, and state changes are conveyed correctly.
5. If a real defect is found, fix the component and add a focused regression test. If the check is a false positive or not applicable, document the evidence and rationale in the audit record; do not add a blanket rule suppression.
6. Rerun axe on both affected surfaces and the full primary-route set. Record the exact commit, tool versions, result, and disposition for each incomplete item.

### Evidence and release wording

- The recorded audit evidence is an automated scan result, not a manual assistive-technology assessment.
- Until both incomplete checks have evidence-backed dispositions, track Notes and Memory Review as **audit follow-up open**.
- Do not describe the application as WCAG 2.2 AA conformant or certified based solely on automated results. The keyboard, screen-reader, contrast, zoom/reflow, focus, and target-size checks in the verification plan remain distinct evidence requirements.
- The referenced acceptance record is [Issue #42](https://github.com/JoTalbot/humanity-os/issues/42), which records the automated result and explicitly does not claim manual WCAG 2.2 AA certification.

