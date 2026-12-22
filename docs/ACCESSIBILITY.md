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


## Current automated evidence and interpretation

The CI and release workflows run `scripts/accessibility_audit.mjs` as a browser-based axe-core scan against login and the primary workspace screens. The CI workflow also includes a keyboard-focus visibility assertion. The audit is automated and should be rerun on the exact candidate commit; its output is not a substitute for testing every state or assistive-technology combination.

The latest recorded successful accessibility gate in the coordination board is CI run #3171 for PR #645's exact head. It reports the WCAG 2.2 A/AA browser audit as successful. This is historical evidence for that commit, not evidence for arbitrary later commits; the current branch must pass its own CI.

The owner cancelled manual WCAG verification as a release gate. This changes the release process, not the design target: WCAG 2.2 AA remains the adopted target. Do not claim certified or complete WCAG conformance. Keep known limitations and any future automated violations visible, and do not mark a screen conformant solely because axe reports zero violations.

## Automated audit maintenance

- Keep the axe scan in both CI and release workflows; do not make it advisory or silently skip it.
- Scan login and all primary workspace tabs, including the security and agent screens.
- Treat axe violations and incomplete checks as failures requiring triage.
- Preserve the keyboard focus assertion and ensure controls remain reachable by keyboard.
- Automated scans cannot reliably verify meaningful focus order, screen-reader announcements, accessible error recovery, zoom/reflow behavior, or all target-size and contrast edge cases. Record these as coverage limits rather than silently implying they were tested.
