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

The following checks are useful engineering evidence when performed and recorded:

1. Automated axe-core or equivalent scan on all primary routes and important states.
2. Keyboard-only walkthrough of login, knowledge, document upload/search/source navigation, memory approval, and security/session management.
3. Screen-reader spot checks with NVDA + Firefox and VoiceOver + Safari where available.
4. Contrast, reflow/zoom, focus visibility, target-size, and error-identification checks.
5. Record each finding, severity, reproduction steps, owner, and fix commit; rerun targeted checks after fixes.

Automated checks alone do not prove WCAG conformance. The verification plan describes desirable engineering evidence, not a release gate. The project owner's recorded decision cancels mandatory manual WCAG verification as a release requirement. Do not describe the product as WCAG 2.2 AA conformant or certified without sufficient supporting evidence.

## Current verification status (2026-12-20)

The repository contains an automated accessibility smoke test in `tests/test_accessibility_smoke.py`. It checks that the rendered home page has exactly one main landmark, at least one named navigation landmark, unique element IDs, programmatically labelled form controls, and named buttons. It also checks that the stylesheet includes visible `:focus-visible` styling and a `prefers-reduced-motion: reduce` rule.

These checks are a useful structural regression guard, but they do **not** measure color contrast, target dimensions, focus obstruction, keyboard completion of every workflow, dynamic announcements, reflow at 320 CSS pixels, zoom behavior, or actual screen-reader output. They are not an axe-core scan and do not establish WCAG conformance.

The latest recorded axe-core evidence is documented separately in `docs/WCAG_AUDIT_TRIAGE.md`: automated checks passed, with incomplete `aria-prohibited-attr` checks for Notes and Memory Review. Those incomplete checks are evidence gaps, not confirmed violations or passes. The manual verification items remain optional engineering follow-up under the owner's decision; they are not release blockers. Continue to distinguish violations, incomplete checks, and unassessed areas, and do not claim WCAG 2.2 AA conformance based only on a smoke test or green CI run.
