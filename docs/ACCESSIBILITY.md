# Accessibility target — WCAG 2.2 AA

## Adopted target and evidence boundary

The project owner has approved **WCAG 2.2 Level AA** as the design and implementation target for HUMANITY ONE's first-party web interface. This is a target, not a certification or a claim that every success criterion has been independently verified.

The owner cancelled manual accessibility verification as a release gate on 2026-12-22. The active automated release evidence is the Playwright + axe-core browser audit and the basic keyboard-focus visibility assertion in CI. Do not reintroduce a manual walkthrough, assistive-technology sign-off, or owner confirmation as a blocker unless the project owner changes that decision.

The automated audit covers login, overview, notes, documents, memory review, agents, and security at the configured desktop viewport. axe runs WCAG 2.0/2.1 A/AA and WCAG 2.2 AA rules. The script now treats both violations and incomplete axe checks as failures: incomplete checks require investigation rather than being silently counted as a pass. CI also checks that a keyboard focus indicator is visible. These checks are useful regression evidence but do not exercise every interaction, viewport, browser, or assistive technology.

## Scope

The target applies to first-party screens, states, dialogs, forms, navigation, error and status feedback, and responsive layouts. Third-party browser PDF rendering is outside the application's control; the application must still provide accessible source metadata and a usable alternative path.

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

## Automated verification

The CI audit is the current release-gate evidence. It launches the local application, audits login and the primary workspace tabs with axe-core, reports violations and incomplete checks, and performs a basic visible-focus assertion. Run the repository CI workflow for the exact candidate commit; do not copy results from an older HEAD and describe them as current.

The static accessibility smoke tests additionally check a single main landmark, named navigation, unique HTML IDs, programmatic form-control labels, accessible button names, `:focus-visible`, and reduced-motion CSS support.

## Known coverage limits

The current browser audit uses one desktop viewport and Chromium. It does not establish complete keyboard operability, focus order/obscuration, screen-reader announcements, zoom/reflow at 400%, target-size conformance, or behavior in Firefox/Safari. These remain known coverage limits, not current owner-mandated release gates. Automated results must not be described as a formal WCAG conformance certification.

If a future automated run reports a violation or incomplete check, record the affected screen, axe rule, impact, target selector, and remediation commit; fix or explicitly document the unresolved issue before treating that run as clean.
