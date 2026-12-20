# Accessibility target — WCAG 2.2 AA

## Adopted target and release decision

The project owner has approved **WCAG 2.2 Level AA** as the design/conformance target for HUMANITY ONE's first-party user-facing web interface. It applies to all first-party screens, states, dialogs, forms, navigation, error/status feedback, and responsive layouts. Third-party browser PDF rendering is outside application control; the application must still provide accessible source metadata and a usable alternative path.

The owner explicitly cancelled manual WCAG verification as a release gate. Automated accessibility evidence remains part of CI, but a manual assistive-technology audit is not a current release blocker. This decision does **not** mean that every WCAG criterion has been manually verified or that the product is certified conformant. Do not claim full WCAG 2.2 AA conformance certification.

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

## Automated verification currently in CI

The Playwright/axe-core browser audit in `scripts/accessibility_audit.mjs` covers the login screen, authenticated overview, Notes, Documents, Memory Review, Agents, and Security tabs. It runs axe rules tagged `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, and `wcag22aa`, records violations, and makes a basic visible-focus assertion after keyboard navigation. The release CI workflow also runs this audit.

The audit script prints axe `incomplete` rule IDs for operator visibility; incomplete checks are not automatically converted into failures. Review those IDs and their affected states rather than treating a zero-violation result as proof that every criterion was evaluated. The automated scan does not replace manual checks for screen-reader behavior, full keyboard task completion, zoom/reflow at multiple widths, target-size edge cases, or all focus-order scenarios.

The latest integration evidence recorded in `BOARD.md` is CI run #3189 on code HEAD `9bd9b3d1c573d8219fccf62050357ee8ff0ac3ba`; the full workflow, including the WCAG 2.2 A/AA browser audit, passed. That evidence is tied to that exact code snapshot and is not a claim about later commits or a formal conformance audit. Run CI against the exact candidate HEAD before a release.

## Finding and evidence handling

When an automated violation appears, record the screen/state, axe rule ID, impact, affected selector, reproduction steps, and fix commit; rerun the targeted state and full CI audit. Preserve `incomplete` results separately from violations. Do not relabel an incomplete check as a pass or a violation as a warning without documented rationale.

The previous `aria-prohibited-attr` incomplete result on hidden Notes/Memory Review inputs was addressed by removing the invalid ARIA attribute and excluding hidden inputs from the smoke parser's interactive-control naming checks; subsequent CI evidence is recorded in `docs/REPOSITORY_STATUS.md`. Recheck this on future exact-head runs.

## Deferred manual checks (not a release gate)

For future quality work, useful manual checks remain: keyboard-only completion of login, knowledge, document upload/search/source navigation, memory review, and security/session workflows; NVDA + Firefox and VoiceOver + Safari spot checks where available; contrast, reflow/zoom, focus visibility/order, target size, and error identification. Their deferral follows the owner's release-gate decision and must not be represented as completed verification.
