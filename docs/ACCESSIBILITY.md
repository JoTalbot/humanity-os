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

Automated checks alone do not prove WCAG conformance. Per the owner decision recorded in `BOARD.md` (2026-12-22), manual WCAG walkthroughs, assistive-technology checks, and owner acceptance are not release or development gates. Automated CI checks remain the project evidence; do not describe them as a completed WCAG conformance certification.


## Latest automated audit findings and disposition

The repository's historical axe-core run reported an incomplete `aria-prohibited-attr` check on Notes and Memory Review. The follow-up investigation traced this to an ARIA naming attribute on a hidden knowledge-record identifier input. Hidden inputs are not exposed as interactive controls to assistive technology, and ARIA naming attributes are prohibited on them. The attribute was removed, and the accessibility smoke parser was corrected to exclude `input[type=hidden]` from interactive form-control naming checks. The repository status records a subsequent successful exact-head CI run (#47576389632), including the automated axe WCAG 2.2 A/AA browser audit.

Interpretation:

- The earlier incomplete check is a historical finding with a documented code/test correction; it is not evidence of a remaining user-facing violation.
- Keep the hidden-input exclusion narrowly scoped to `input[type=hidden]`; do not weaken naming checks for visible controls.
- Continue running the automated axe scan across login, overview, Notes, Documents, Memory Review, Agents, and Security, plus the keyboard-focus smoke assertion.
- Report violations and incomplete checks separately. A passing automated scan is useful regression evidence, not proof of full WCAG 2.2 AA conformance.
- No manual audit is scheduled or required under the current owner decision.
