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
2. Optional keyboard-only coverage of login, knowledge, document upload/search/source navigation, memory approval, and security/session management; record unavailable coverage as untested rather than passed.
3. Optional screen-reader spot checks with NVDA + Firefox and VoiceOver + Safari where available; absence of these tools is not a release blocker.
4. Automated contrast, reflow/zoom, focus visibility, target-size, and error-identification checks where supported.
5. Record each finding, severity, reproduction steps, owner, and fix commit; rerun targeted checks after fixes.

Automated checks alone do not prove WCAG conformance. Manual keyboard and assistive-technology checks are useful optional coverage, but are not a release gate under the owner's current decision. The target itself is adopted and must not be described as a completed conformance certification until sufficient evidence exists.


## WCAG 2.2 AA review checklist

Use this checklist when reviewing new screens and when triaging browser-audit output. A criterion is not considered satisfied merely because its component uses semantic HTML.

| WCAG 2.2 criterion | Review focus | Evidence to retain |
|---|---|---|
| 1.4.3 Contrast (Minimum) | Normal and large text in every theme and state | Measured foreground/background ratios |
| 1.4.10 Reflow | 320 CSS px viewport and 400% zoom; no two-dimensional scrolling except content that inherently requires it | Viewport, route, and screenshot or test output |
| 1.4.11 Non-text Contrast | Controls, boundaries, focus indicators, and meaningful graphical objects | Measured adjacent-color ratios |
| 2.1.1 Keyboard / 2.1.2 No Keyboard Trap | All actions and dismissal paths reachable without a pointer | Keyboard walkthrough steps |
| 2.4.7 Focus Visible / 2.4.11 Focus Not Obscured (Minimum) | Visible indicator and focused component not fully hidden by sticky content, dialogs, or overlays | Focus-state screenshots and route/state |
| 2.5.7 Dragging Movements | Any drag interaction has a single-pointer alternative that does not require dragging | Alternative interaction test |
| 2.5.8 Target Size (Minimum) | Pointer targets meet 24 by 24 CSS px or a documented WCAG exception | Target dimensions and spacing |
| 3.3.1 Error Identification / 3.3.3 Error Suggestion | Errors are identified in text and provide a correction when known | Invalid-input test and announced message |
| 3.3.7 Redundant Entry | Information already supplied in the same process is not requested again without a WCAG exception | Multi-step flow test |
| 3.3.8 Accessible Authentication (Minimum) | Authentication does not require a cognitive-function test unless an allowed alternative/supporting mechanism is provided | Password-manager, paste, and alternative-mechanism checks |
| 4.1.2 Name, Role, Value / 4.1.3 Status Messages | Controls expose programmatic names/state; status changes are announced without moving focus | Accessibility-tree and live-region assertions |

## Automated audit scope and interpretation

Run the configured WCAG browser audit in CI and retain the exact commit SHA, workflow run, browser/version, route/state coverage, axe-core results, and incomplete/untested checks. The audit output must retain incomplete rule IDs, impact, affected selectors, check messages, and related selectors so follow-up work can distinguish an untestable rule from an actual violation. Do not log raw element HTML or user-provided content as diagnostic evidence. At minimum, ensure the audit exercises login, overview, notes, documents, memory review, agents, and security screens, including representative validation and status states where fixtures allow.

A zero-violation axe-core result means only that the automated rules exercised by that run found no violations. It does not prove keyboard completeness, screen-reader usability, meaningful focus order, correct error recovery, or full WCAG conformance. Do not convert a clean scan into a certification claim.

The owner has removed manual WCAG verification as a release gate (see `docs/RELEASE_READINESS.md`). This changes release gating, not the product's WCAG 2.2 AA design target or the obligation to fix reproducible accessibility defects. Automated results must still be reported precisely, and untested criteria must not be described as passed.

## Finding triage

For each automated or manually observed issue, record:

- criterion and severity/impact;
- exact route, component, and UI state;
- viewport, browser, and relevant theme;
- reproducible steps and expected versus observed behavior;
- whether the finding is reproducible and the automated rule involved;
- owner, fix commit, and exact-head retest result.

Prioritize blockers that prevent task completion, keyboard access, authentication, or understanding of errors. Re-test the changed state and nearby responsive/keyboard states after a fix. Do not suppress an axe rule globally to make CI green; use a narrowly scoped documented exception only when the content is genuinely outside the criterion and the exception is justified.
