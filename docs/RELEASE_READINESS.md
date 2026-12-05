# Current release-readiness update — 2026-12-05

## Current candidate and verified state

- **Engineering readiness estimate: 90%.** This is a milestone estimate based on implemented capabilities and passing automation, not a percentage of tests or a claim of production readiness.
- Repository: `JoTalbot/humanity-os`.
- Candidate: [PR #35](https://github.com/JoTalbot/humanity-os/pull/35), branch `docs/reconcile-document-intelligence-status`, base `main`.
- Candidate HEAD: `b2b958b0b727a3bd62d7699c3e7287b6a06dc708`.
- PR #35 is open and mergeable, **171 commits ahead / 0 behind** `main`; it is not merged.
- `main` remains unchanged at `bb631d130ea6f9b75f77bab94fd48ac861142038`.
- Latest exact-HEAD full CI passed: [push #950](https://github.com/JoTalbot/humanity-os/actions/runs/47555415756) and [PR #951](https://github.com/JoTalbot/humanity-os/actions/runs/47555420335).
- Validation: **275 tests passed, 1 warning**; Ruff and Node syntax checks passed; `pip-audit` found no known vulnerabilities; wheel and sdist built and passed distribution verification; clean-venv package, CLI and UI smoke tests passed.

## Work completed in the 75% → 90% batch

- Added a bounded offline OCR evaluator with Unicode normalization, page-level CER/WER, per-language results, manifest path containment, file-size limits, and total-work limits.
- Added a real isolated OCR CI fixture assertion for CER/WER on generated printed English text. This is a synthetic baseline only, not real-scanner validation.
- Added accessibility smoke tests for unique IDs, programmatic labels, named buttons, main/navigation landmarks, keyboard focus styling, and reduced-motion support. These are useful automated checks, not a formal WCAG audit.
- Added a tag-triggered release workflow. It verifies version/tag agreement, requires a real license file and resolved license metadata, requires the tagged commit to be on `main`, reruns quality/security checks, builds distributions, checks them with Twine, generates SHA-256 checksums, and only then publishes a GitHub Release.
- Encrypted SQLite backup create/verify/restore is implemented. Encrypted restore also writes an encrypted pre-restore safety copy before replacing the active database. Wrong passphrases and tampering fail closed; destination files are not overwritten.

## Product boundary for 0.1

- The supported product is a **single-owner, local-only workspace**. The API remains loopback-only and no external provider is configured by default.
- MFA, multi-user isolation, remote deployment, and remote password recovery are outside the 0.1 scope. The local owner can rotate/reset the password through the local CLI.
- Isolated PDF/DOCX/OCR parsing requires Linux bubblewrap. Non-Linux parsing fails closed; Linux is the supported 0.1 runtime target.
- Backup passphrases are owner-held and not recoverable by HUMANITY OS. Store them separately in a trusted password manager.

## Remaining gates before a truthful public release

1. **License and governance:** no `LICENSE` file exists and `pyproject.toml` still contains placeholder license metadata. Stewardship, licensing, governance, retention/deletion guarantees, provider policy, and sustainability decisions remain unresolved. The new release workflow intentionally blocks until these are resolved by the owner.
2. **Real-world OCR:** provide a private representative English/Ukrainian scan corpus with human-checked page transcripts, run `humanity-os-ocr-eval`, review critical fields, and record results. Generated CI fixtures cannot substitute for real scans.
3. **Accessibility:** select the formal conformance target (recommended starting point: WCAG 2.2 AA) and complete a full audit. Current smoke tests do not prove conformance.
4. **Operational recovery:** perform a clean Linux restore and crash-recovery exercise with disposable data. Manual operator acceptance remains deferred by owner and is not treated as a development gate.
5. **Integration:** merge the reviewed PR to `main`, create a version tag matching `pyproject.toml`, and let the release workflow pass. No tag or public release has been created.

## Release decision

The engineering 90% milestone is reached, but **the final public release is not ready**. The legal/license gate and real-world OCR validation are substantive blockers, not paperwork to wave away. Do not merge, tag, publish, deploy, or claim 100% readiness until the remaining gates are resolved.

---

# Historical release-readiness snapshot — 2026-12-05

## Candidate and validation

- Repository: `JoTalbot/humanity-os`.
- Integration candidate: [PR #35](https://github.com/JoTalbot/humanity-os/pull/35), branch `docs/reconcile-document-intelligence-status`, base `main`.
- Latest implementation checkpoint: `1817fa25bbe9375ba547d41f57d1c13711e7c649`; **158 commits ahead / 0 behind** `main`.
- `main` remains unchanged at `bb631d130ea6f9b75f77bab94fd48ac861142038`.
- PR #35 is open and mergeable, not merged. No merge, release, publication, or deployment has been performed.
- Exact implementation HEAD `1817fa25bbe9375ba547d41f57d1c13711e7c649` passed [push CI run #924](https://github.com/JoTalbot/humanity-os/actions/runs/47551269776) and [PR CI run #925](https://github.com/JoTalbot/humanity-os/actions/runs/47551274883): Ruff, Node syntax check, **261 pytest tests**, pip-audit (no known vulnerabilities), wheel/sdist build, distribution-content verification, and clean-virtual-environment packaged-app smoke test.

## Completed local 0.1 implementation

- Fail-closed single-owner authentication, Argon2id password storage, opaque sessions, CSRF protection, login throttling, and loopback-only enforcement at the ASGI boundary.
- Versioned workspace export/import schema 1.5.0 with domain data, document originals/provenance, memory and agent lifecycle records, append-only history, integrity checks, and exclusion of credentials/live session material.
- Explicit owner-approved memory lifecycle and constrained, lease-fenced local Agent Runtime.
- Provider-neutral Model Gateway, local source-context manifest, provenance-only citation validation, and source-grounded answer orchestration. No provider is active by default; consent alone cannot activate outbound traffic.
- Bounded PDF/DOCX parsing in a no-network, resource-limited bubblewrap worker; optional scanned-PDF OCR via PDFium/Tesseract is explicit opt-in.
- Original PDF/DOCX retrieval verifies the retained binary SHA-256. PDFs open inline; DOCX files download with safe response headers.
- Owner-authenticated document deletion removes text, chunks, and original binary atomically. If memory references exist, explicit provenance detachment is required and is preserved in append-only, portable memory history.
- Workspace source navigation links library entries, search hits, context sources, and answer citations to exact chunks and parser locators.
- Automated end-to-end owner journey covers login/CSRF, note and document creation, context preparation, explicit memory approval, archive/restore, no-provider behavior, export secret exclusion, and logout.
- Owner Security UI lists active browser sessions without exposing credentials, supports CSRF-protected revocation of other sessions, and allows current-password-verified atomic password rotation that revokes all sessions. Four new regressions cover session secrecy, CSRF, revocation, password rotation, and bearer-token separation.

## Remaining release blockers and owner decisions

These are not software tasks that can be truthfully marked complete by changing code or checkboxes:

- **Real-world OCR quality:** CI validates a generated scanned-PDF fixture, not representative scans from real devices and document conditions. Confidence remains heuristic, not calibrated probability.
- **Encryption and recovery:** encrypted backups, key recovery, and an at-rest encryption policy remain open. Current exports and backups contain plaintext personal data and require encrypted storage managed by the operator.
- **Identity scope:** password recovery, MFA, and multi-user isolation are not implemented. Browser session inventory/revocation and password rotation are implemented; the supported product boundary remains one local owner.
- **Accessibility:** responsive/keyboard/reduced-motion basics exist; a formal WCAG target and audit remain outstanding.
- **Governance and legal decisions:** stewardship structure, licensing, governance, retention/deletion guarantees, provider activation policy, and sustainability remain open in `architecture/OPEN_DECISIONS.md`.
- **Operational validation:** cross-platform clean-machine restore and crash-recovery validation remain unvalidated. Manual operator acceptance was deferred by the owner and is not a current development gate.
- **Deployment:** the app intentionally remains loopback-only. Remote/public deployment, external provider activation, and external integrations are not included or authorized.

## Release decision

The local 0.1 implementation candidate is CI-validated, but **HUMANITY OS is not 100% production-ready** while the listed product, privacy, governance, and operational decisions remain open. Do not claim production readiness or formal security/accessibility certification. PR #35 remains open and unmerged; no release or deployment has occurred.

---

# Live candidate status — 2026-11-24 (measured against GitHub at this update)

- Active candidate: PR #29, open Draft, branch `fix/agent-lease-side-effects-audit`, base `integration/humanity-one-0.1`.
- Current candidate HEAD: `d9ecab8863cc916377c7d34face77d0e53f2bf7e`.
- Candidate vs integration base: **258 ahead / 0 behind**.
- Candidate vs `main`: **669 ahead / 1 behind**, status `diverged`; merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`. The one main-only commit is `ac46e16728382c0af800421978f0bf7df6943de9` and must be preserved during any separately authorized reconciliation.
- GitHub reports no combined status checks on this exact HEAD. No CI run or test execution is claimed for this candidate.
- PR #29 has zero unresolved inline review threads. PR #28 remains a historical implementation/reference branch and must not be merged independently; PR #26 remains the integration-foundation reference.
- Latest implementation increment serializes dependency-cycle validation and relation insertion in SQLite with `BEGIN IMMEDIATE`; the current regression suite includes cycle rejection. This code has not been executed in this update.
- Manual clean-machine setup and backup/restore/import acceptance remain **DEFERRED by owner**, unvalidated, and are not current development gates. Independent security review is not required or a release gate.
- Remaining product-policy work includes privacy/key recovery and retention, licensing/governance, accessibility and supported-platform decisions. These must be recorded as unresolved decisions rather than represented as completed capabilities.
- No merge, rebase, cherry-pick, force-push, ref rewrite, tag, release, publication or deployment was performed. `main` and `integration/humanity-one-0.1` remain untouched.

This live snapshot supersedes older numeric topology and HEAD claims below. Historical CI results apply only to their exact recorded commit SHAs.

---

# Live candidate status — 2026-11-19 (measured before this status-note commit)

- Active candidate: PR #29, open Draft, branch `fix/agent-lease-side-effects-audit`, base `integration/humanity-one-0.1`.
- Measured HEAD: `a0f50af4e628c791865e95f6018dd488e6727ec1`.
- Candidate vs integration base: **251 ahead / 0 behind** (merge base `bfaf67c9cfaad81ec66a430c05cc25294f429979`).
- Candidate vs `main`: **662 ahead / 1 behind**, status `diverged`; merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- No combined status checks or PR-triggered workflow runs are attached to this HEAD. Tests and workflows were not executed in this batch; the candidate is not CI-validated.
- Reasoning traversal now fetches adjacency per visited claim rather than relying on a global latest-100 graph slice. Older roots and their links remain discoverable; each visited claim is bounded to 100 edges, with truncation reported. A regression test covers a root edge pushed outside the former global window; it was added but not run.
- Answer Engine prompt-budget boundary and provider-backed answers capability documentation fixes from the previous batch remain included.
- Manual operator acceptance remains DEFERRED and unvalidated. Independent security review is not required or a release gate.
- No merge, rebase, cherry-pick, force-push, ref rewrite, tag, release, publication, deployment, test run or workflow dispatch was performed. `main` and the integration base remain untouched.

---

# Current candidate status — 2026-11-18 (latest batch)

- Active candidate: PR #29, open Draft, branch `fix/agent-lease-side-effects-audit`, base `integration/humanity-one-0.1`.
- Topology measured immediately before this status-note commit at HEAD `66eaf0631d9fdb36d9242799afdccb501298fa2f`; this note is a documentation-only commit following that measurement.
- Candidate vs integration base: **186 ahead / 0 behind**.
- Candidate vs `main`: **597 ahead / 1 behind**, status `diverged`; merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- No workflow runs are attached to this exact HEAD. The gateway metadata regression tests were added but have not been executed.
- This batch rejects blank provider/model identifiers, normalizes surrounding whitespace, tightens the regression assertion to the sanitized `ModelProviderFailure` type, and updates the Model Gateway contract documentation.
- Manual operator acceptance remains deferred and unvalidated. Independent security review is not required.
- No merge, rebase, cherry-pick, force-push, ref rewrite, release, publication, or deployment was performed. `main` and the integration base remain untouched.

---

# Current candidate status — 2026-11-18

- Active candidate: PR #29, open Draft, branch `fix/agent-lease-side-effects-audit`, base `integration/humanity-one-0.1`.
- Measured candidate HEAD before this documentation batch: `e6332b81ccdf66b8850cb1397fa219162b5451ed`.
- Candidate vs integration base: **177 ahead / 0 behind**.
- Candidate vs `main`: **588 ahead / 1 behind**, status `diverged`; merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- No combined status checks are attached to the measured HEAD. The current workflow runs on pushes to `main` or manual dispatch; historical CI results do not validate this candidate HEAD.
- Manual operator acceptance, including clean-machine setup and the backup/restore/import walkthrough, is **DEFERRED by owner**. Do not schedule or execute the runbook. Its scenarios remain unvalidated, not passed, and are not current development gates.
- Independent security review is not required and is not a release gate.
- Do not merge, rebase, cherry-pick, force-push, rewrite refs, publish, release, or deploy without separate authorization. Preserve the one main-only commit and original PR provenance during any future history reconciliation.

The detailed chronological notes below are historical evidence tied to their recorded commit SHAs. They do not override this current status or later owner decisions.

---



## Development cadence update (2026-11-18)

Development now uses the milestone-based validation policy in [DEVELOPMENT_CADENCE.md](DEVELOPMENT_CADENCE.md). Full CI no longer runs on every feature-branch push; it runs on pushes to main and by explicit manual dispatch. Targeted checks are reserved for completed feature batches and changed critical invariants. Full regression, packaging, dependency audit and packaged-app smoke validation remain a deliberate HUMANITY ONE 0.1 RC gate.

The successful CI run recorded above belongs to the earlier candidate HEAD stated in that section. The workflow-trigger change and documentation updates made after that run have not been revalidated by a new CI run. Do not describe the current branch HEAD as CI-validated until the full workflow is manually dispatched against that exact commit.


## Follow-up implementation batch — 2026-11-18

- Serialized Agent Runtime first-start schema creation and legacy lease-column migration under SQLite `BEGIN IMMEDIATE`, preventing concurrent same-host workers from racing duplicate `ALTER TABLE` operations.
- Added a focused regression test for two concurrent initializers migrating the same legacy database.
- Updated `docs/AGENT_RUNTIME.md` with the startup/migration guarantee.
- No tests or workflows were run for this small implementation batch, in accordance with the milestone-based validation cadence. The new regression test is pending the next focused Agent Runtime validation batch.
- The candidate HEAD recorded when this note was first added is historical; it is not the current branch HEAD. Previously recorded successful CI runs apply only to their exact historical commit SHAs.


## Source-grounded answer integration — 2026-11-18

- Added authenticated `POST /v1/answers` to connect local bounded document retrieval to the explicitly injected provider-neutral Model Gateway.
- Provider processing requires per-request `allow_provider_processing: true`; the default is false. No provider is configured by default, so consent cannot activate outbound traffic by itself.
- Generated output must cite one or more supplied `[S#]` labels unless it returns the documented insufficient-evidence response. Unknown/missing citation labels are rejected.
- Response includes source document/chunk provenance and explicitly reports that semantic entailment is not verified. Prompts, completions and answers are not persisted by this route.
- Added focused API tests for consent, success/provenance, missing citations, default authentication and absent provider. Tests have not yet been run.


## Evidence integrity follow-up — 2026-11-18

- The source-grounded answer service now re-fetches and verifies every full source chunk after the provider returns, checking current document/chunk hashes and provenance before any answer is returned.
- If a cited source was edited, deleted or otherwise no longer matches the retrieved evidence during generation, the answer is discarded and `POST /v1/answers` returns HTTP 409 for a fresh-context retry.
- Added a focused regression test that mutates a source during the provider call and expects fail-closed behavior.
- Tests and workflows have not been run for this increment. The targeted Agent Runtime and Answer Engine checks remain queued for the next validation milestone; no CI-green claim is made for the current HEAD.


## Evidence-aware Reasoning Engine increment — 2026-11-18

- Added latest-per-source/evidence assessment retrieval to the append-only evidence assessment store.
- Reasoning runs now include the latest recorded human evidence assessment for each exact evidence link and the latest source-level assessment, without changing or deleting assessment history.
- The API injects the existing evidence assessment store into the Reasoning Engine; no duplicate assessment ledger is created.
- Added a regression test proving that a later human review is the one surfaced in a new reasoning run.
- Added `docs/REASONING_ENGINE.md` defining the contract and epistemic limits.
- Tests/workflows have not been run for this increment. The Reasoning Engine regression suite remains pending targeted validation.

## Reasoning-to-Answer integration — 2026-11-18

- `POST /v1/answers` can now accept an optional root claim and bounded traversal controls, create an immutable reasoning run, and provide a compact representation of claims, typed relations, claim assessments, evidence provenance, and latest evidence assessments to the provider.
- The graph is explicitly marked as untrusted explanatory context. Factual answer claims still require `[S#]` citations to local document passages; semantic entailment remains unverified.
- Explicit provider consent is checked before the reasoning run is created when a root claim is supplied. No provider or external integration was added.
- Reasoning context is size-bounded before transmission; response metadata links to the reasoning run and reports prompt-context truncation.
- Exact post-generation source verification now fetches each chunk by document/chunk ID rather than relying on its position in a bounded search result. Full-chunk verification works when the prompt excerpt is truncated.
- Added integration regression coverage for reasoning context, latest reviewed evidence, and truncated source excerpts.
- Tests/workflows have not been run for this increment. Targeted Answer Engine and Reasoning Engine validation remains outstanding.

## Source-lineage integration — 2026-11-18

- Reasoning Runs now embed the bounded Evidence Independence report for the selected claims' parent knowledge records.
- The report surfaces declared independence groups, shared upstream derivation clusters, and unknown lineage. It does not infer independence from URLs, publishers or hashes.
- The report is capped at 500 declared sources. If the cap is exceeded, the run remains available and explicitly marks lineage analysis as unassessed.
- Answer Engine receives a compact bounded lineage summary alongside claims, relations and evidence assessments when a root claim is supplied.
- Added regression coverage for dependent-source clusters in reasoning snapshots and assertion that lineage context reaches the answer provider. Tests/workflows have not been run.

## Comparative hypothesis evidence profiles — 2026-11-18

- Extended `POST /v1/reasoning/compare` with per-hypothesis profiles for claim classifications, evidence stance counts, review states, source counts, independence groups, dependency edges and unknown lineage.
- Added shared and hypothesis-specific evidence-link sets, identified by `(knowledge_id, evidence_id)` rather than URL alone.
- Distinguishes manually assessed links from `review_required` triage and truly unassessed links.
- Explicitly remains descriptive; no hypothesis ranking, truth probability, quality score or automatic verdict is produced.
- Added a regression test covering shared/unique evidence and assessed/review-required states. Tests/workflows have not been run for this increment.

## Structured contradiction discovery — 2026-11-18

- Reasoning Runs now detect candidate pairs with matching non-empty structured subject/predicate/object, exact scope/temporal-scope/modality and opposite explicit polarity.
- Candidate records include both claim IDs and a machine-readable basis. They are separate from explicit reviewer-authored `contradicts` graph edges.
- Detection is deterministic and narrow; it does not perform semantic entailment, infer negation from prose, or create graph edges.
- Answer Engine receives bounded potential-contradiction context.
- Added regression coverage for normalized structured matches and propagation into the Answer Engine prompt. Tests/workflows have not been run.

## Temporal consistency and dependency paths — 2026-11-18

- Added `temporal_claim_differences` for matching structured propositions with distinct non-empty time labels; preserves both claims and same/opposite polarity.
- Opposite-polarity claims with distinct time labels are not automatically reported as direct contradiction candidates.
- No date parsing, interval overlap, chronological ordering or change-over-time inference is performed.
- Added `declared_dependency_paths`, containing only traversals made entirely of explicit `depends_on` relations, with exact claim and relation IDs.
- Dependency edges are not described as proven causality. Answer Engine receives bounded temporal and dependency context with explicit caveats.
- Added regression tests for temporal variants, dependency chains and prompt propagation. Tests/workflows have not been run.

## Owner workflow decision update — 2026-11-18

- Independent security review is not required and is not a release gate.
- Retain focused engineering review, explicit technical limitations, and the milestone-based validation policy in `DEVELOPMENT_CADENCE.md`.
- Routine feature work does not trigger broad test campaigns. Run focused checks after completed feature batches or changes to critical invariants; reserve one full configured CI run for the exact HUMANITY ONE 0.1 release-candidate commit.
- No manual workflow dispatch or broad test campaign was initiated by this documentation update.

## Live branch topology snapshot — 2026-11-18

Fresh GitHub comparison after the documentation-alignment batch:

- PR #29 head: `f478bdd1a40c17d0ee995e118917b077b79ffb93` on `fix/agent-lease-side-effects-audit`; base: `integration/humanity-one-0.1` at `bfaf67c9cfaad81ec66a430c05cc25294f429979`.
- Candidate vs integration base: **161 commits ahead, 0 behind**.
- Candidate vs `main`: **572 commits ahead, 1 behind**, comparison status `diverged`; merge base: `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- GitHub currently reports PR #29 open, Draft, and mergeable. This metadata does not resolve the divergent history or authorize merging.
- The current head has no combined commit status checks attached. Historical CI runs do not validate this head.
- The one main-only commit and the full stacked history still require an explicit, provenance-preserving integration decision. Do not attempt a blind merge, rebase, cherry-pick, force-push, or ref rewrite.

This snapshot supersedes all earlier numeric ahead/behind counts in this file and the integration plan. Re-run the comparison before any future integration decision; branch counts are time-sensitive.

## Live branch topology snapshot — 2026-11-18 (governance/roadmap alignment)

- Current PR #29 head: `6f4da5feb8d43e9d8e18c8af1a123837f3c26cb4`.
- Candidate vs `integration/humanity-one-0.1`: **164 commits ahead, 0 behind**.
- Candidate vs `main`: **575 commits ahead, 1 behind**, status `diverged`; merge base remains `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- The PR is open and Draft. GitHub's mergeable flag is metadata only and does not resolve the divergent `main` history.
- Governance and roadmap drafts now distinguish ordinary focused engineering review from a separate independent security review; the latter is not part of the 0.1 delivery plan.
- No tests or workflows were run for these documentation-only updates. The current HEAD has no confirmed CI validation.
- The operator acceptance runbook remains unexecuted; legal stewardship, licensing, identity recovery/MFA, encryption/key recovery, retention guarantees, accessibility target and provider-specific controls remain open decisions.

This snapshot supersedes the previous topology snapshot above.


## Live topology correction — 2026-11-18 15:26 UTC+2

Fresh GitHub API comparison after the earlier snapshots:

- PR #29 current head: `d790d3351eab534154709ca0089f210255fdfcac`; base branch `integration/humanity-one-0.1` at `bfaf67c9cfaad81ec66a430c05cc25294f429979`.
- Candidate vs `main`: **576 commits ahead, 1 behind**, status `diverged`; merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- Candidate vs `integration/humanity-one-0.1`: **165 commits ahead, 0 behind**.
- PR #29 remains `open`, Draft; GitHub mergeability metadata is not a substitute for resolving the divergent history.
- This live snapshot supersedes all earlier numeric topology counts in this document. No history rewrite, merge, force-push, test run, workflow dispatch, release or deployment was performed for this correction.


## Final topology measurement before this snapshot commit — 2026-11-18 15:26 UTC+2

- Measured candidate head: `f5e661b2e54a095313f6d7d2adfaa59a1f994257`.
- Against `main`: 578 ahead, 1 behind (diverged); merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- Against `integration/humanity-one-0.1`: 167 ahead, 0 behind.
- This measurement is intentionally tied to the exact input SHA above; this note itself is a subsequent documentation-only commit. Re-run comparisons before any history operation.


## Owner decision — operator acceptance deferred (2026-11-18)

The owner has cancelled the HUMANITY ONE 0.1 manual operator-acceptance runbook for the current development phase. Do not schedule or execute the clean-machine procedure, backup/restore/import walkthrough, or collect operator evidence as part of current work. The runbook remains archived as reference material only. Its non-execution is not a current development blocker and must not be reported as an active release gate. This decision does not claim that those operational scenarios have passed; their status is deferred/unvalidated. Continue with implementation, branch-history reconciliation, and milestone-based automated validation. Revisit operator acceptance only after a separate owner decision.


## Live topology and validation snapshot — 2026-11-18

- Measured HEAD: `e6332b81ccdf66b8850cb1397fa219162b5451ed`.
- Candidate vs `integration/humanity-one-0.1`: **177 ahead / 0 behind**.
- Candidate vs `main`: **588 ahead / 1 behind**, `diverged`; merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- PR #29 is open and Draft. Its base is `integration/humanity-one-0.1` at `bfaf67c9cfaad81ec66a430c05cc25294f429979`.
- No combined status checks are attached to this HEAD. No tests or workflows were run during this documentation batch.
- `security/THREAT_MODEL.md` now reflects same-host SQLite lease coordination, clock-skew limitations, the lack of application-level backup encryption, and the owner's deferral of manual operator acceptance.
- The current owner decision remains: manual clean-machine and backup/restore/import acceptance is deferred, unvalidated, and not a current gate.

This measurement is tied to the exact SHA above. The documentation commit that follows changes the branch HEAD; re-run comparisons before any future history operation.


## Lease-fenced proposal rollback regression — 2026-11-18

- Added a focused regression test proving that a curator memory proposal and its terminal Agent Runtime event roll back together if lease ownership is lost before the terminal commit.
- The test also verifies that no proposal or proposal audit event survives, and that the still-running invocation is subsequently recovered as interrupted exactly once.
- Implementation is unchanged; this closes a test-coverage gap around the existing single-transaction side-effect fence.
- Test execution and CI were not run for this test-only increment. The check remains pending.
- No merge, history rewrite, release, publication, or deployment was performed.


## Expired-worker lease renewal regression — 2026-11-18

- Added a focused regression test proving that a worker cannot renew an already expired lease or resurrect a run after recovery.
- The test verifies exactly one interrupted transition and preserves the two-event append-only history.
- Runtime implementation is unchanged; this adds coverage for the lease-expiry boundary in the existing conditional update.
- Tests and CI were not run. The new regression remains pending execution.


## Agent lease configuration validation — 2026-11-18

- Agent Runtime now rejects boolean, non-finite, zero and negative lease durations during store construction.
- This prevents invalid configuration such as NaN or infinity from reaching lease-expiry arithmetic and producing undefined runtime behavior.
- Added parameterized regression coverage for zero, negative, NaN, positive/negative infinity and boolean values.
- Updated the Agent Runtime contract and threat model.
- Tests and CI were not run for this increment; the new cases remain pending targeted validation.


### Model Gateway timeout configuration validation — 2026-11-18
- Gateway constructor now accepts only numeric, finite timeout values in the documented 0.1–120 second range; booleans, strings, NaN and infinities are rejected with a stable ValueError.
- Added parameterized regression coverage for invalid timeout configuration.
- Updated the gateway contract documentation. Tests and CI remain unrun for this increment.


### Model Gateway request numeric validation — 2026-11-18
- Model generation requests now reject non-finite temperature values (NaN and positive/negative infinity) while retaining the documented inclusive 0.0–1.0 range.
- Added regression coverage for non-finite values and valid boundary values.
- Updated the public request contract. Tests and CI remain unrun for this increment.


### Citation parsing and reasoning-prompt budget hardening — 2026-11-18
- Citation provenance validation now accepts only the exact lowercase `[src-<24 hex>]` marker format. Malformed source markers are surfaced as explicit unverified checks instead of being silently ignored.
- Added regression coverage for malformed markers.
- Reasoning-to-Answer context preparation now has a last-resort compact fallback when unusually large scalar metadata still exceeds the serialized prompt budget. The fallback drops graph payload rather than sending an oversized context.
- Added regression coverage using pathological oversized metadata and asserting the serialized context stays within 24,000 characters.
- Tests and CI were not run for this increment; the new regression cases remain pending targeted validation.


### Model request input coercion — 2026-11-18
- Temperature validation now rejects booleans and string inputs before Pydantic numeric coercion, in addition to rejecting NaN and infinities.
- Added regression cases for both booleans and numeric-looking strings.
- Tests and CI were not run for this increment; regression coverage remains pending targeted validation.


### Latest measured topology — 2026-11-18
- Candidate HEAD: `6415194717ba1d2293829091feecea93a5b49700`.
- 215 commits ahead / 0 behind `integration/humanity-one-0.1`.
- 626 commits ahead / 1 behind `main`; history remains divergent at merge base `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- No workflow run or commit status is attached to this exact HEAD. The candidate is not CI-validated.
- PR #29 remains open Draft. GitHub reports mergeable, but this does not resolve the divergent `main` history.


### Strict per-request provider consent typing — 2026-11-19
- `allow_provider_processing` now requires an actual JSON boolean. String and numeric lookalikes are rejected at request validation instead of being coerced into consent.
- Omitted consent remains false; provider invocation remains gated by explicit true.
- Added API regression coverage for string and numeric consent values.
- Tests and CI were not run for this increment; targeted validation remains pending.


### Strict provider-consent input and current candidate snapshot — 2026-11-19
- `allow_provider_processing` requires a strict JSON boolean; strings and numeric lookalikes are rejected instead of being coerced into consent.
- Added API regression coverage for string and numeric consent values and documented the request contract.
- Measured implementation HEAD: `cf3e9636119d14132fb9f5df1717ad30a5763ea0`.
- At that HEAD: 220 commits ahead / 0 behind `integration/humanity-one-0.1`; 631 ahead / 1 behind `main`, divergent at `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- No workflow run or combined commit status is attached to the measured HEAD. The new regression has not been executed.
- PR #29 remains open Draft. No merge, history rewrite, release, publication or deployment was performed.


### Consent regression fixture correction — 2026-11-19
- Restored the `_add_source` test helper assertion after inserting strict-consent cases; the test file structure was re-read from GitHub after the correction.
- New consent tests cover string and numeric values rejected by strict request validation.
- No tests were executed; this correction is source-inspected only.
- Corrected implementation/test HEAD: `68fb246e56b8625d330c667808870f6860ad9a17`.
- No workflow run or commit status is attached to this HEAD.


## SQLite rollback-journal cleanup — 2026-11-19

- Workspace deletion now removes the SQLite rollback-journal (`-journal`) sidecar as well as the main database, WAL and SHM files after the verified safety backup and checkpoint.
- Safety-backup destination checks for both deletion and portable import reject the rollback-journal path, matching the existing database/WAL/SHM protections.
- Portable import removes a stale rollback journal before replacing the active database.
- Updated the workspace-portability regression to exercise the rollback-journal destination guard. Tests and CI were not run for this focused change; the regression remains pending execution.


## SQLite backup and restore sidecar protection — 2026-11-19

- Backup destinations and restore safety-backup destinations now reject aliases of the active database and its `-wal`, `-shm`, and `-journal` sidecars.
- Restore accepts only a regular non-symlink source file, verifies and stages it, checkpoints the active database, removes stale SQLite sidecars, then replaces the database.
- Added parameterized regressions for backup and restore path collisions against the database and all three sidecars.
- Updated local operations guidance. Tests and CI were not run; these new regressions remain pending targeted execution.


## Live candidate update — 2026-11-24

- PR #29 HEAD at this snapshot: `08c15719aa8bfd4261e6a369754160af63b889f8`.
- Dependency-cycle protection now acquires SQLite `BEGIN IMMEDIATE` before checking reachability and inserting a `depends_on` edge. This serializes competing writers and prevents two concurrent opposite-edge inserts from jointly creating a cycle.
- Added a concurrent insertion regression test and documented the same-host SQLite locking boundary. The test has not been run.
- Candidate vs integration base: **256 ahead / 0 behind**. Candidate vs `main`: **667 ahead / 1 behind**, divergent at `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- No combined status checks are attached to this HEAD. No tests or workflows were run; the candidate is not CI-validated.
- PR #29 remains open Draft. No merge, rebase, cherry-pick, force-push, ref rewrite, tag, publication or deployment was performed. `main` and the integration base remain untouched.


## Live candidate update — 2026-11-24 (directed graph traversal)

- Implementation HEAD before this documentation update: `eb92e9819fc1acff6119dbfea7f8c69f5bd8d97a`.
- Reasoning traversal now follows directed `supports`, `depends_on`, and `refines` edges only from source to target. Symmetric `contradicts` and `duplicates` edges remain traversable from either endpoint.
- Incoming directed edges are excluded when the run is rooted at their target, ensuring every returned relation references claims present in the same bounded reasoning snapshot.
- Added a regression for the dangling incoming-edge case and aligned the graph contract and Reasoning Engine documentation. Test not run.
- At the measured implementation HEAD: 263 commits ahead / 0 behind `integration/humanity-one-0.1`; 674 ahead / 1 behind `main`, divergent at `de57a48d8d57c023d02ee1c337e29bb557451a9a`.
- No combined status checks are attached to the measured HEAD. No tests or workflows were run; candidate is not CI-validated.
- PR #29 is intended to remain open Draft against `integration/humanity-one-0.1`. No merge, history rewrite, release or deployment was performed.
