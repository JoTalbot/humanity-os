# WCAG 2.2 A/AA audit notes

**Target:** WCAG 2.2 Level AA, as adopted in `docs/ACCESSIBILITY.md`.  
**Evidence reviewed:** `scripts/accessibility_audit.mjs`, CI/release workflow invocation, `docs/WORKSPACE_UI.md`, and the accessibility verification plan.  
**Disposition:** The automated axe scan is a useful regression gate. It is not a complete WCAG conformance audit. This document records coverage limits; it does not create a manual acceptance or release gate.

## What the automated gate currently covers

The Playwright script launches Chromium at a 1280 × 900 viewport, opens the login screen, authenticates with `HUMANITY_OS_A11Y_PASSWORD`, then scans:

- Login
- Workspace overview
- Notes
- Documents
- Memory review
- Agents
- Security

axe-core is restricted to WCAG 2.0 A/AA, WCAG 2.1 A/AA, and WCAG 2.2 AA tags. Any axe violation makes the script exit non-zero. The script also performs one basic visible-focus assertion after a Tab key press. CI and the tagged release workflow invoke this script.

## Coverage gaps / audit observations

1. **Single viewport:** the automated scan uses only 1280 × 900. It does not exercise narrow reflow, 200%/400% zoom, orientation changes, or text-spacing overrides.
2. **Limited state coverage:** each primary tab is scanned in its initial visible state. Dialogs, menus, validation errors, upload progress/failure, empty states, pagination, confirmation flows, and session-expiry states are not systematically opened.
3. **Focus check is narrow:** one Tab press checks that some outline or box shadow exists. It does not prove logical focus order, no focus trap, no obscured focus, restoration after dialogs, or keyboard completion of each workflow.
4. **Screen-reader checks are absent:** the script does not run NVDA/Firefox or VoiceOver/Safari and cannot verify announcement quality, accessible names in context, or dynamic status/error announcements.
5. **Visual coverage is incomplete:** target size/spacing, contrast in disabled/focus/status states, text zoom, reflow, and non-color cues are not covered comprehensively. axe's `incomplete` items are logged as IDs, not treated as failures or retained as a detailed report artifact.
6. **Evidence retention:** the script prints pass counts and incomplete rule IDs, but does not persist a structured, versioned audit report with browser version, commit SHA, viewport/state matrix, and reviewer evidence.

These are limitations of the current verification harness, not claims that a specific UI defect was observed in the reviewed source. Under the project process decision recorded in BOARD.md Rule 11 (2026-12-22), these unautomated checks are documented coverage limitations and optional future quality improvements, not pending mandatory acceptance, owner sign-off, or release blockers.

## Coverage improvement matrix

| Area | Useful future coverage improvement | Current automated evidence |
|---|---|---|
| Keyboard | Exercise login, note edit/delete, document upload/source navigation, memory approval, agent invocation, session revocation/password change without a pointer | One Tab-key focus assertion only |
| Focus | Check visible and unobscured focus, predictable order, modal/menu entry and return, and absence of keyboard traps | Not proven by the single Tab assertion |
| Reflow / zoom | Add 320 CSS px viewport and 400% zoom at a 1280 CSS px baseline; check permitted exceptions to two-dimensional scrolling | Not covered by current script |
| Contrast | Measure text 4.5:1 (or 3:1 large text), and UI components/focus indicators 3:1 against adjacent colors | Not covered comprehensively by current script |
| Target size | Check WCAG 2.2 AA 24 × 24 CSS px minimum or documented spacing/exception | Not covered by current script |
| Screen reader | Add NVDA + Firefox and VoiceOver + Safari spot checks for landmarks, labels, status, errors, dialogs, and source navigation | Not run by Playwright axe scan |
| States | Exercise error/success/progress, dialogs, menus, upload and confirmation states | Expand automated state coverage |
| Reporting | Store JSON report keyed by exact commit and attach available evidence | Not implemented |

## Acceptance and reporting guidance

- Treat an axe violation as a regression detected by the existing automated quality gate; fix it or document an explicit evidence-based disposition.
- Do not treat axe passes as proof of full WCAG 2.2 AA conformance.
- Do not describe the coverage gaps above as outstanding mandatory manual checks, required reviewer sign-off, or a release gate. Optional future verification may improve confidence but is not required by the current project process.
- Re-run the exact-head CI audit after UI changes; retain the run URL and commit SHA.
- Keep the project statement accurate: WCAG 2.2 AA is the adopted target. The current automated scan provides partial evidence only; no complete conformance audit or certification is claimed.
