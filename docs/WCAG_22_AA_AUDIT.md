# WCAG 2.2 AA audit scope and verification record

## Conformance target

The adopted target is WCAG 2.2 Level AA for first-party user-facing screens and states. This document records the limits of the current automated evidence and the manual work still required. It is **not** a conformance statement or certification.

## Current automated evidence

The repository contains two complementary checks:

- `tests/test_accessibility_smoke.py` checks server-rendered HTML structure (main and named navigation landmarks, unique IDs, form-control labels and accessible button names) and verifies that workspace CSS contains visible-focus and reduced-motion support.
- `scripts/accessibility_audit.mjs`, run by the CI workflow's browser-audit step, injects axe-core and scans the login screen, workspace overview, Notes, Documents, Memory Review, Agents and Security tabs. Its axe run selects WCAG 2.0/2.1 A/AA and WCAG 2.2 AA tags. It also performs a limited focus-style smoke check after one Tab key press.

These checks are useful regression signals, but their passing status would not establish full WCAG 2.2 AA conformance. The browser scan is limited to the listed routes/states and the focus smoke check does not prove that focus remains visible, unobscured, or correctly managed throughout every workflow. The HTML parser and CSS token checks are also not substitutes for browser/assistive-technology evaluation.

## Required manual verification

Track the following as explicit release-validation work. Record the browser/AT version, viewport, reproduction steps, affected component, severity, owner, and fix commit for every finding.

| Area | Manual check | Minimum workflow/state |
|---|---|---|
| Keyboard | Complete all primary tasks without a pointer; verify logical order, no keyboard trap, skip/navigation behavior, and operable custom widgets | Login, tabs, search, document/source navigation, memory review, agent invocation, security/session controls |
| Focus | Verify visible focus, focus not obscured by sticky headers/dialogs, and focus return after closing overlays | Every dialog, menu, validation error and tab transition |
| Reflow/zoom | At 320 CSS px width and 400% zoom, verify no two-dimensional page scrolling except content that inherently requires it; no loss of controls or information | Login and every primary workspace tab |
| Contrast | Measure text, large text, controls, boundaries, focus indicators and status/error states in all themes/states | Default, hover, focus, disabled, success, warning and error |
| Target size/spacing | Check WCAG 2.2 minimum target-size requirements and applicable spacing exceptions | Navigation, icon buttons, close controls, inline actions |
| Forms/errors/status | Confirm instructions and errors are programmatically associated; status/progress/success updates are announced without moving focus unexpectedly | Login failure, empty/invalid search, upload failure, async operations |
| Screen readers | Verify names, roles, values, landmarks, headings, table/list structure and dynamic announcements | NVDA + Firefox and VoiceOver + Safari where available |
| Motion/flashing | Verify reduced-motion behavior and absence of unsafe flashing | Loading, transitions, dialogs and status changes |
| Authentication | Ensure password managers and paste work; avoid inaccessible cognitive tests | Login and any future recovery/authentication flow |

## Audit execution and reporting

1. Run the focused structural tests and the CI browser axe scan on the exact candidate commit.
2. Complete the manual matrix above; do not infer success from axe's pass count.
3. Triage each finding with severity, affected WCAG criterion, reproduction steps, owner and fix commit.
4. Re-run the relevant automated and manual checks after remediation.
5. Report a criterion as verified only when there is recorded evidence for the relevant page/state and input modality. Keep unverified items explicitly open.

## Current known evidence gaps

The automated checks do not currently demonstrate full keyboard coverage, focus-not-obscured behavior, 320 CSS px reflow/400% zoom, measured contrast, target-size compliance, comprehensive form/status announcements, or screen-reader interoperability. These are verification gaps, not assertions that a specific defect is present. The formal assistive-technology and manual audit remains outstanding.
