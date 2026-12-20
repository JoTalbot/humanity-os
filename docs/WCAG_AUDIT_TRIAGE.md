# WCAG 2.2 AA audit triage

**Reviewed:** 2026-12-20  
**Scope:** The latest accessibility evidence recorded on the repository's default-branch documentation, plus the current accessibility policy. This is a triage record, not a new browser or assistive-technology audit.

## Findings and disposition

| Evidence | Finding | Disposition |
|---|---|---|
| Exact-head CI run [#47632279351](https://github.com/JoTalbot/humanity-os/actions/runs/47632279351) | The automated axe-core workflow passed, but reported *incomplete* `aria-prohibited-attr` checks on Notes and Memory Review. | No axe violation was recorded for these checks. `incomplete` means axe could not determine the result automatically; it must not be reported as a pass or as a confirmed defect. |
| Earlier hidden-field correction in `docs/REPOSITORY_STATUS.md` | A hidden knowledge-record identifier had an ARIA naming attribute. The attribute was removed and the smoke parser was adjusted to ignore `input[type=hidden]`, which is not an interactive control exposed to assistive technology. | The known hidden-input misuse was corrected. This does not, by itself, explain or close every later incomplete axe check. |
| Owner decision recorded in `docs/REPOSITORY_STATUS.md` | Manual WCAG verification was explicitly cancelled as a release requirement. | Respect the decision. Automated axe scans and the keyboard focus assertion remain engineering evidence only; do not claim certified or fully verified WCAG 2.2 AA conformance. |
| Current board item F1 / PR #633 | Theme-toggle UX acceptance (keyboard, focus, contrast, and reflow) remains a manual hand-off. | Keep this product-specific acceptance visible to Agent 6/integration. It is not evidence of a newly discovered WCAG defect and is not silently closed by this triage. |

## Required interpretation

- The latest recorded axe result is **automated pass with incomplete checks**, not a clean zero-incomplete audit.
- The incomplete `aria-prohibited-attr` checks are unresolved evidence gaps for the Notes and Memory Review states, not confirmed violations.
- Do not add ARIA naming attributes to hidden inputs. If these checks recur, inspect the rendered DOM in the affected states and identify the exact elements axe could not evaluate before changing markup.
- Continue running the automated accessibility workflow in CI. Record the exact commit/run and distinguish violations, incomplete checks, and manual findings.
- Manual screen-reader/keyboard/reflow verification is not a release gate under the recorded owner decision. If the owner re-enables it, track it as a separate scoped task with reproducible steps and assistive-technology/browser details.

## Release wording

Use: "Automated axe-core accessibility checks passed; the recorded run had incomplete `aria-prohibited-attr` checks on Notes and Memory Review. This is not a WCAG conformance certification."

Do not use: "WCAG 2.2 AA certified", "fully WCAG compliant", or "all accessibility checks clean" based only on the automated result.
