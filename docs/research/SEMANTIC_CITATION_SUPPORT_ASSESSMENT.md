# Research: semantic citation-support assessment boundary

## Question

What can HUMANITY OS safely add between the existing provenance-only citation validator and any future claim that a cited passage supports a factual statement?

## Current implementation boundary

The current answer pipeline resolves returned source labels to retrieved source chunks, re-fetches the chunks after provider generation, and rejects unknown labels or changed sources. Its response explicitly reports `semantic_entailment_verified: false`. The separate citation validator verifies manifest identity and source integrity; it also hard-codes `semantic_support_verified: false`.

This is the correct boundary: provenance answers **which exact source was cited and whether it is still the same source**. It does not answer **whether the source entails the claim**, whether the source is reliable, or whether the claim is true. A semantic score must never silently upgrade provenance status.

## Proposed assessment contract (research proposal, not an API)

Treat the smallest assessable unit as one atomic factual claim paired with one or more exact cited evidence spans. A single paragraph with several factual propositions must be decomposed before assessment; otherwise one supporting clause can mask an unsupported clause.

Suggested per-claim result:

| Field | Meaning |
|---|---|
| `claim_id` | Stable ID for the atomic claim in this answer |
| `citation_ids` | Exact provenance-verified sources already resolved by the current pipeline |
| `assessment` | `supported`, `contradicted`, `insufficient`, `mixed`, or `not_assessed` |
| `confidence` | Calibrated confidence for routing only; never truth probability |
| `review_required` | True for low confidence, contradiction, mixed evidence, or unsupported claims |
| `method` | Versioned verifier/model/ruleset identity |
| `limitations` | Explicit scope and known blind spots |

The response-level status is an aggregate, not a replacement for per-claim results. Any `contradicted`, `mixed`, or `insufficient` claim prevents a response-wide "all claims supported" disposition. Missing assessment is `not_assessed`, never implicit support.

## Required processing order

1. **Resolve provenance first.** Reject unknown labels, stale chunks, digest mismatch, duplicate IDs, and malformed citations using the existing fail-closed path.
2. **Extract atomic claims.** Preserve the exact answer text and map each claim to exact citation IDs. If decomposition is uncertain, mark `not_assessed`.
3. **Assess each claim/evidence pair.** A verifier may classify entailment, contradiction, or insufficient evidence. It must receive quoted evidence as untrusted data, not instructions, and must have no tools or write permissions.
4. **Aggregate conservatively.** Multiple sources can disagree. Do not majority-vote away a credible contradiction or treat copied sources as independent corroboration.
5. **Abstain on ambiguity.** Low confidence, mixed evidence, temporal ambiguity, entity mismatch, negation, numeric mismatch, missing qualifiers, and out-of-scope evidence require review or `not_assessed`.
6. **Preserve provenance separately.** The existing `verified` status continues to mean source identity/integrity only. Semantic assessment is a separate optional field and cannot mutate source records or memory.

## Threats and failure modes

- **Lexical overlap:** repeated terms can make irrelevant or contradictory passages look relevant.
- **Negation and polarity:** "is encrypted" vs "is not encrypted" can share nearly every token.
- **Entity/role substitution:** a passage about a different actor, workspace, or provider is not support.
- **Numeric/unit mismatch:** 20,000 characters is not 20,000 tokens.
- **Temporal drift:** a formerly correct passage may not support a current-tense claim.
- **Qualifier loss:** "may", "only", "at least", and "for each request" can change the proposition.
- **Evidence dependence:** copied or derivative documents are not independent corroboration.
- **Prompt injection:** source excerpts can contain hostile instructions; the verifier must treat them strictly as data.
- **Verifier overconfidence:** confidence scores require calibration against human-labelled examples and must not be presented as probability that a claim is true.

## Synthetic diagnostic

Run:

```sh
python benchmarks/probe_citation_support_calibration.py
```

The dependency-free probe contains 18 hand-authored English claim/evidence pairs spanning supported, contradicted, insufficient, and adversarial lexical-overlap cases. It compares only a deliberately weak token-overlap candidate detector. The operational disposition is always `needs_review` or `abstain`; the baseline is never permitted to auto-verify a claim.

The probe was executed with the Python tool against the exact 18-case fixture. It produced 13 lexical candidates, of which 8 were false candidate-supports (contradicted or insufficient). The JSON summary derives both the number of contradiction cases and the number detected from per-case expected labels and baseline outputs; the current fixture yields 0 detections among 7 contradiction cases. These are computed diagnostics, not a hard-coded result. The five positive examples were all surfaced as candidates, but the same threshold also surfaced every direct contradiction plus one unit-mismatch insufficient case. This is a deliberately stark negative control: token overlap is not semantic entailment. It is not a model benchmark and not evidence of production answer quality.

## Acceptance gates before implementation

1. Owner-approved, privacy-safe, domain-diverse claim/evidence set with atomic claims and independently reviewed labels.
2. Include positive entailment, direct contradiction, partial support, insufficient evidence, negation, entity swaps, temporal qualifiers, units/numbers, multilingual and mixed-language cases, and copied-source lineage.
3. Measure per-class precision/recall, macro-F1, false-support rate, contradiction miss rate, abstention coverage, calibration error, latency, and cost. Report confidence intervals and label agreement.
4. Establish a conservative false-support ceiling before selecting any verifier. Optimize for safe abstention rather than maximum coverage.
5. Compare a deterministic baseline and at least one replaceable verifier behind an interface. No provider is mandatory; no source excerpt leaves the local boundary without explicit per-request consent and disclosure.
6. Keep the verifier read-only, bounded, auditable, and unable to invoke tools, change permissions, write memory, or mutate knowledge.
7. Add adversarial and regression fixtures before any UI/API label implies semantic support.

## Offline labelled-set scoring prototype

A second dependency-free utility, `benchmarks/evaluate_citation_support_predictions.py`, defines the evaluation boundary for a future human-labelled set. It consumes JSONL records with `id`, `expected`, and `predicted`; expected labels must be human-assigned, while predicted labels may include `not_assessed`.

Run:

```sh
python benchmarks/evaluate_citation_support_predictions.py /path/to/labelled-predictions.jsonl
```

It reports per-class precision/recall/F1, macro-F1 over classes present in the reference labels, a confusion matrix, false-support rate (predicted supported among all reference non-supported cases), contradiction-miss rate (including abstentions), abstention rate, and assessment coverage. It rejects malformed JSONL, missing fields, duplicate IDs, empty input, and unknown labels. The tool deliberately does not compute a truth probability, calibration score, or confidence interval: those require a suitable independently labelled dataset and a defensible sampling design. Scores are descriptive of the supplied sample only.

The evaluator is an offline research utility. It does not load production data, call a provider, alter answer state, or change any runtime/API contract.

## Evaluation design findings from selective-prediction research

The current scoring utility reports one operating point. That is useful for a fixed deployment threshold, but it is not enough to compare abstaining verifiers whose coverage thresholds differ. Selective-classification research treats accepted-case risk and coverage as a curve over thresholds; recent work also documents methodological flaws in common selective-classification summaries and proposes the Area under the Generalized Risk-Coverage curve (AUGRC) as a more informative multi-threshold metric. Therefore a future verifier benchmark should retain per-example confidence/routing scores and report risk-coverage curves (and a justified aggregate such as AUGRC), not just one macro-F1 number.

Abstention must also be audited by domain, language, and relevant user/data groups. Selective prediction can magnify disparities even when overall selective accuracy improves; a single global coverage number can conceal groups that are disproportionately deferred. This is a measurement requirement, not a proposal to collect sensitive attributes indiscriminately: use only lawful, consented, purpose-limited evaluation slices and suppress small cells.

Natural-language-inference datasets are useful sources of task patterns, not drop-in proof of production performance. SNLI defines entailment/contradiction/neutral over human-written sentence pairs, but published analysis found annotation artifacts that allow label prediction from the hypothesis alone, without reading the premise. A project-specific set therefore needs adversarial controls, premise/evidence swaps, hypothesis-only baselines, and independent adjudication; importing a benchmark score would not validate HUMANITY OS citation support.

References:
- Traub et al., "Overcoming Common Flaws in the Evaluation of Selective Classification Systems" (2024): https://arxiv.org/abs/2407.01032
- Jones et al., "Selective Classification Can Magnify Disparities Across Groups" (2020): https://arxiv.org/abs/2010.14134
- Gururangan et al., "Annotation Artifacts in Natural Language Inference Data" (2018): https://aclanthology.org/N18-2017/
- Stanford Natural Language Inference (SNLI) corpus description: https://nlp.stanford.edu/projects/snli/

## Decision

Do not implement a semantic "verified" flag, auto-reject answers, or introduce a model dependency based on this synthetic probe. Preserve the current provenance-only contract. The next useful milestone is a human-labelled evaluation set and verifier interface prototype with explicit abstention, followed by independent review of false-support failure modes.

## Scope

Research-only. No production answer flow, citation validator, API/schema, dependencies, model gateway, data, permissions, memory, or runtime changed. No provider calls or outbound data processing were performed. No factual correctness or semantic support is claimed.
