# WCAG 2.2 A/AA audit findings review

Review date: 2026-12-20  
Scope: repository accessibility target, documented axe-core runs, Playwright audit script, and current workspace markup.  
Disposition: **Pass with limitations for the automated checks; no conformance certification.**

## Owner-approved verification boundary

The owner selected WCAG 2.2 AA as the product target, then explicitly cancelled manual WCAG verification as a release requirement. The accepted evidence is automated axe-core scans and a basic keyboard-focus assertion. This review does not reinstate the cancelled manual gate and does not claim full WCAG conformance.

## Evidence reviewed

- `docs/ACCESSIBILITY.md`: adopted target and broader verification plan.
- `docs/REPOSITORY_STATUS.md`: historical audit notes and owner decisions.
- `docs/WORKSPACE_UI.md`: implementation claims and known UI limitations.
- `scripts/accessibility_audit.mjs`: axe tags, route coverage, reporting and exit criteria.
- `src/humanity_os/static/index.html`: current semantic structure, native controls, labels, and tab navigation.
- Recorded exact-head CI #47632279351: axe workflow passed but reported incomplete `aria-prohibited-attr` checks on Notes and Memory Review.
- Recorded exact-head CI #3189 / run ID 50630946722: the integration board records the WCAG 2.2 A/AA browser audit step as SUCCESS. The detailed per-screen axe output for that run was not present in the reviewed repository evidence.

## Findings

### A11Y-1 — Historical hidden-input ARIA misuse was addressed

The repository status records an earlier axe incomplete result for `aria-prohibited-attr` associated with the hidden knowledge-record identifier. The corrective change removed the prohibited ARIA attribute and changed the smoke parser to ignore `input[type=hidden]`, which is not an interactive control exposed to assistive technology.

**Disposition:** addressed in source according to the repository status record. Do not re-add accessible-name ARIA attributes to hidden inputs. If a hidden field becomes visible or interactive, reassess it as a normal form control.

### A11Y-2 — axe incomplete checks are reported but do not fail the audit

The current Playwright script logs the IDs in `report.incomplete`, but its failure counter is populated only from `report.violations` (plus the basic focus assertion). Therefore a green audit can coexist with incomplete axe checks. This is expected axe behavior: incomplete checks require human review and are not automatically violations.

The recorded run #47632279351 explicitly retained incomplete `aria-prohibited-attr` checks on Notes and Memory Review. A later CI record #3189 reports the browser audit step as successful, but the detailed output was not found in the reviewed source material. The evidence therefore does not establish whether those incomplete checks disappeared, remained, or changed targets.

**Disposition:** no proven WCAG violation remains in the available records, but the incomplete-check state is not conclusively closed. Because the owner cancelled manual WCAG verification, this remains a documented evidence limitation rather than a release blocker. Do not report the audit as “zero incomplete” without the actual run output.

### A11Y-3 — Automated route and interaction coverage is intentionally partial

The script scans login, overview, Notes, Documents, Memory Review, Agents, and Security at a 1280×900 viewport. It also performs one generic Tab focus-style assertion. It does not automate narrow reflow, text zoom, complete keyboard workflows, screen-reader behavior, all dialogs/error states, target-size measurement, or contrast sampling across all dynamic states.

**Disposition:** scope is accurately described as automated browser evidence, not a complete WCAG 2.2 AA audit. Manual checks remain owner-deferred. If the owner later reopens manual verification, use the broader checklist in `docs/ACCESSIBILITY.md` and capture evidence for each scenario.

## Recommended maintenance

1. Preserve the current axe scan and its WCAG 2.2 AA tags.
2. Keep incomplete check IDs visible in CI logs; do not silently treat them as passes.
3. If automated evidence is to be strengthened without reinstating manual acceptance, publish the per-screen `incomplete` IDs (and axe node targets where available) as a CI artifact so future reviewers can compare exact runs.
4. Keep the basic focus assertion labelled as a smoke check; it is not a substitute for keyboard-only or assistive-technology testing.
5. Update the audit evidence when a new exact-head CI run is available; distinguish violations, incomplete checks, and passed checks.

## Final assessment

- No confirmed unresolved WCAG violation is identified in the reviewed records.
- The historical hidden-input ARIA issue is recorded as corrected.
- Incomplete axe checks were reported on Notes and Memory Review in run #47632279351; their later status cannot be proven from the available run summary.
- CI #3189's recorded SUCCESS is positive automated evidence, not proof that every axe incomplete check was cleared.
- Manual WCAG verification remains cancelled by owner decision. WCAG 2.2 AA remains the design target, not a certified conformance claim.
