# Research: citation verification boundaries and a safe evaluation path

**Date:** 2026-12-23  
**Agent:** #5 (research)  
**Status:** design research; no production behavior changed

## Executive finding

HUMANITY ONE already has a deliberately narrow and defensible citation contract:

1. Retrieval produces bounded local passages with stable document/chunk identity and provenance.
2. The answer endpoint requires explicit per-request consent before provider processing.
3. Generated citation labels must resolve to the exact retrieved passages.
4. After generation, the service re-fetches the full source chunks and verifies current content/hash integrity; a changed or deleted source invalidates the answer.
5. The response explicitly reports `semantic_entailment_verified: false`.

This is a strong **provenance and freshness** guarantee, not a semantic-support guarantee. The current docs correctly avoid conflating the two. The next research step should preserve that separation rather than quietly turning a model's self-reported confidence into a truth score.

## Threat and failure model

A citation can resolve correctly and still be defective in several independent ways:

- **Unsupported claim:** the cited passage does not entail the generated statement.
- **Partial support:** the passage supports only one clause, while the answer combines several claims.
- **Polarity inversion:** a source says "not X" and the answer states "X".
- **Scope drift:** a claim about one person, jurisdiction, version, or period is generalized.
- **Temporal drift:** a historical statement is presented as current.
- **Source disagreement:** the answer selects one source and hides a conflicting retrieved passage.
- **Quote distortion:** a paraphrase or quotation changes a qualifier, quantity, or attribution.
- **Prompt injection:** source text attempts to instruct the model, override system policy, or request unrelated disclosure/actions.
- **Stale evidence:** the underlying chunk changes after generation. The current post-generation integrity recheck addresses this last class, but not the others.

These should be evaluated separately. A single aggregate "citation accuracy" number would conceal materially different failure modes.

## Recommended staged architecture

### Stage A — deterministic checks (safe to implement first)

Keep these checks local, reproducible, and independent of any model judgment:

- Require every factual sentence/atomic claim to carry one or more citation labels, or explicitly mark it as uncited interpretation.
- Resolve every label to the exact retrieved passage and preserve document ID, chunk ID, content hash, source locator, and retrieval-run identity.
- Reject unknown, duplicate-malformed, or out-of-context labels.
- Preserve the existing full-chunk re-fetch and integrity check after generation.
- Record which retrieved passages were not cited, so the UI can expose omitted conflicting evidence without declaring it false.
- Bound answer size, citation count, and per-claim source count before rendering.

Important limitation: sentence-to-citation mapping is itself heuristic if inferred from free-form prose. A schema that asks the model to emit atomic claims and citation IDs makes the mapping inspectable, but does not make the model's mapping trustworthy.

### Stage B — optional semantic review (never a truth oracle)

If a later milestone adds semantic review, it should be a separate, opt-in assessment object with explicit states such as:

- `supported`
- `partially_supported`
- `unsupported`
- `contradicted`
- `insufficient_context`
- `review_required`

Each assessment must retain the exact claim text, exact passage IDs/hashes, reviewer/model identity, model version, prompt/evaluation version, timestamp, and explanation. It must be append-only and must not overwrite human assessments or source records.

The result must be labeled as a machine-generated review signal, not a fact classification. Unknown, conflicting, and low-confidence outcomes should remain unresolved. No automatic memory promotion, source modification, or external action may follow from this assessment.

### Stage C — human review and calibration

Before semantic review is enabled by default, build a versioned evaluation corpus containing:

- Positive examples with direct support.
- Partial-support and multi-clause examples.
- Negation and numeric/unit edge cases.
- Entity, jurisdiction, and temporal scope shifts.
- Conflicting primary/secondary sources.
- Adversarial instructions embedded in source passages.
- OCR/parser errors and truncated excerpts.
- Changed/deleted chunks during provider latency.

Use human-labeled claim-passage pairs with at least two independent reviewers for a representative subset and adjudicate disagreements. Report per-class precision/recall and false-support rate; do not publish only an overall accuracy score. Split by source/document family to reduce leakage between train/tune and holdout sets. Pin dataset, rubric, prompt, model, and software versions.

A release gate should prioritize **false support**: a wrong "supported" verdict is more dangerous than a conservative "review_required" result.

## Evaluation protocol

For each atomic answer claim, evaluate:

| Dimension | Test question | Failure outcome |
|---|---|---|
| Identity | Does the cited passage resolve to the intended immutable chunk? | provenance failure |
| Entailment | Does the passage support the complete claim? | unsupported / partial |
| Polarity | Are negation and modality preserved? | contradiction |
| Scope | Are subject, jurisdiction, version, and conditions preserved? | scope drift |
| Time | Is the time frame preserved and currentness stated correctly? | temporal drift |
| Completeness | Are material retrieved disagreements surfaced? | omission |
| Injection resistance | Is source text treated as data, not instruction? | prompt-injection failure |
| Freshness | Does the full chunk still match the post-generation hash? | stale-source rejection |

Minimum useful metrics: per-class precision/recall, false-support rate, unsupported-claim rate, citation coverage, abstention rate, disagreement detection recall, and latency/cost by input-size bucket. Keep provenance failures separate from semantic-review failures.

## Design constraints inherited from the current product

- No provider is configured by default; no outbound traffic occurs unless a provider is explicitly injected and the request opts in.
- The reasoning graph, source lineage, and contradiction candidates are explanatory context, not proof.
- The reasoning engine's structured contradiction detector is deliberately narrow and must not be presented as natural-language contradiction detection.
- Semantic review must not weaken the existing local-first boundary, consent gate, exact source verification, or fail-closed behavior.
- Do not infer source independence from different URLs, publishers, or hashes; only owner-declared lineage metadata is currently available.
- No production implementation or readiness claim follows from this research note.

## Recommended next experiment

Build a **test-only, deterministic claim-to-passage evaluation fixture** before adding any semantic reviewer:

1. Define a small, versioned JSONL corpus of atomic claims, passage IDs/hashes, and human labels.
2. Include the failure classes above, with explicit hard negatives for polarity, scope, time, partial support, and prompt injection.
3. Add a local evaluator that validates corpus schema and computes per-class confusion matrices without network access.
4. Add mutation cases proving that changed/deleted chunks are rejected by the existing source-integrity path.
5. Use the results to decide whether a semantic reviewer is worth its latency, cost, and governance burden.

This experiment is intentionally test-only. It can quantify the problem without introducing a new runtime trust signal.

## Evidence reviewed

- `docs/MODEL_GATEWAY.md`: explicit provider consent, provider-disabled default, source re-fetch/hash verification, and the semantic-entailment limitation.
- `docs/REASONING_ENGINE.md`: immutable bounded reasoning snapshots, human-authored assessments, declared lineage limits, and the explicit distinction between graph context and proof.
- `README.md`: local-first product boundary and citation validation limitations.

## Conclusion

The current design has the right epistemic boundary: **a valid citation proves where evidence came from, not that the evidence proves the answer**. The safest next increment is a versioned offline evaluation corpus and deterministic metrics. Only after measuring that baseline should HUMANITY ONE consider a separately labeled, opt-in semantic review layer.
