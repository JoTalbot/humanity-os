# WCAG 2.2 A/AA audit notes

**Target:** WCAG 2.2 Level AA, as adopted in `docs/ACCESSIBILITY.md`.  
**Evidence reviewed:** `scripts/accessibility_audit.mjs`, CI/release workflow invocation, `docs/WORKSPACE_UI.md`, and the accessibility verification plan.  
**Disposition:** The automated axe scan is a useful regression gate. It is not a complete WCAG conformance audit.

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
5. **Manual visual checks remain:** target size/spacing, contrast in disabled/focus/status states, text zoom, reflow, and non-color cues require targeted review. axe's `incomplete` items are logged as IDs, not treated as failures or retained as a detailed report artifact.
6. **Evidence retention:** the script prints pass counts and incomplete rule IDs, but does not persist a structured, versioned audit report with browser version, commit SHA, viewport/state matrix, and manual reviewer sign-off.

These are limitations of the current verification harness, not claims that a specific UI defect was observed in the reviewed source.

## Recommended follow-up matrix

| Area | Minimum additional check | Current status |
|---|---|---|
| Keyboard | Complete login, note edit/delete, document upload/source navigation, memory approval, agent invocation, session revocation/password change without a pointer | Manual verification required |
| Focus | Visible and unobscured focus, predictable order, modal/menu entry and return, no keyboard trap | Not proven by the single Tab assertion |
| Reflow / zoom | 320 CSS px viewport and 400% zoom at a 1280 CSS px baseline; no two-dimensional scrolling except permitted content | Not covered by current script |
| Contrast | Text 4.5:1 (or 3:1 large text), UI components/focus indicators 3:1 against adjacent colors | Manual verification required |
| Target size | WCAG 2.2 AA 24 × 24 CSS px minimum or documented spacing/exception | Not covered by current script |
| Screen reader | NVDA + Firefox and VoiceOver + Safari spot checks for landmarks, labels, status, errors, dialogs, and source navigation | Not run by Playwright axe scan |
| States | Error/success/progress, dialogs, menus, upload and confirmation states | Expand automated state coverage |
| Reporting | Store JSON report keyed by exact commit and attach reviewer evidence | Not implemented |

## Acceptance guidance

- Treat an axe violation as a release-blocking regression until fixed or explicitly dispositioned with evidence.
- Do not treat axe passes as proof of full WCAG 2.2 AA conformance.
- Do not mark manual checks complete without recording browser/assistive technology, viewport/zoom, tested workflow, result, date, and reviewer.
- Re-run the exact-head CI audit after UI changes; retain the run URL and commit SHA.
- Keep the project statement accurate: WCAG 2.2 AA is the adopted target; formal assistive-technology and end-to-end manual verification remain open.
