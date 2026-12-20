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

## Latest recorded audit and disposition

The repository's latest validated-code record reports an axe-core WCAG 2.2 A/AA scan of the login, overview, notes, documents, memory review, agents, and security screens. It reports **no axe violations and no incomplete axe checks**, plus a basic keyboard-focus visibility assertion. The release-readiness record confirms that the project owner explicitly cancelled manual WCAG verification as a release gate.

No outstanding finding from that recorded automated scan is identified in the current audit notes, so this task does not introduce speculative fixes. Keep the automated scan in CI and retain the adopted WCAG 2.2 AA design target.

**Evidence boundary:** this is automated evidence for the named screens and states, not a complete manual keyboard-only walkthrough, NVDA/VoiceOver evaluation, exhaustive responsive/zoom assessment, or formal WCAG conformance certification. Do not describe the product as WCAG 2.2 AA certified. The owner-cancelled manual audit remains outside the release gate unless the owner reopens it.
