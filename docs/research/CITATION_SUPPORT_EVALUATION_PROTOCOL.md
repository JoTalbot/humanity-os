# Research: citation-support evaluation protocol

## Purpose and boundary

R90 separated citation provenance from semantic support and showed why lexical overlap is an unsafe proxy. R91 defines the next evaluation layer without introducing a verifier, model dependency, production status, or private-data collection.

This protocol evaluates a *frozen verifier output* against an independently adjudicated claim/evidence label. It does not evaluate whether a source is authoritative or whether a claim is true in the world. Provenance validation remains a separate prerequisite.

## Unit of evaluation

One record represents one atomic factual claim and the exact evidence set presented to the verifier. Multi-proposition sentences must be split before annotation. Preserve the claim text, evidence span(s), source identity, and relevant temporal/context qualifiers in the eventual dataset; do not normalize away negation, units, scope, actors, or modality.

Required labels:

- `supported`: cited evidence entails the complete atomic claim within its stated scope.
- `contradicted`: cited evidence conflicts with the claim.
- `insufficient`: evidence is relevant or plausibly related but does not establish or refute the complete claim.
- `mixed`: the evidence set contains material support and material contradiction that cannot safely be reconciled.
- `not_assessed`: no defensible adjudication/verifier decision; excluded from ordinary class metrics and reported separately.

Gold labels require two independent annotators and adjudication of disagreements. Annotation guidance must include partial support, multiple sources, copied-source lineage, temporal drift, entity/role swaps, negation, numeric/unit mismatch, qualifier loss, multilingual cases, and prompt-injection text treated only as data. Record annotator agreement and adjudication provenance; never silently convert disagreement into `insufficient`.

## Frozen input record for the scorer

The dependency-free scorer accepts JSON Lines with one object per line:

```json
{"case_id":"case-001","gold_label":"contradicted","predicted_label":"supported","confidence":0.91,"method_version":"verifier-x@1","evidence_ids":["source-7#span-2"]}
```

Required fields are `case_id`, `gold_label`, `predicted_label`, and `method_version`. `evidence_ids` is an optional list of exact evidence-span identifiers. `confidence` is optional and must be in [0, 1]; it is confidence in the verifier's predicted label for calibration analysis, **not** probability that the claim is true. Abstentions use `predicted_label=not_assessed` and omit confidence. A case ID may appear only once in one evaluation run.

The scorer intentionally does not read raw claim/evidence text, call a model, access providers, or send data anywhere. Dataset governance and privacy review must happen before any real examples are added.

## Required metrics

Report counts and the full gold-by-predicted confusion matrix before aggregate scores. For each adjudicated class, report precision, recall, and F1; report macro-F1 over adjudicated classes with gold support or at least one prediction (`supported`, `contradicted`, `insufficient`, `mixed`); classes absent from both gold and predictions remain null and are not averaged. Also report:

- **False-support rate:** predicted `supported` cases whose gold label is not `supported`, divided by all predicted `supported` cases. If there are no predicted-support cases, report null, not zero.
- **Contradiction miss rate:** gold `contradicted` cases not predicted `contradicted`, divided by all gold contradictions.
- **Coverage:** non-abstained predictions divided by adjudicated cases; report abstention count/rate separately.
- **Selective risk:** error rate among non-abstained predictions. Never hide this behind coverage.
- **Calibration error:** optional equal-width expected calibration error over non-abstained predictions, using confidence that the predicted class is correct. This is calibration to the adjudicated label, not truth probability.

Always publish per-class denominators. Do not compare macro-F1 without the class distribution, label policy, dataset version, verifier version, and confidence intervals. For small datasets, uncertainty intervals and class-stratified sampling matter more than a single headline score.

## Acceptance gates

1. Owner-approved, privacy-reviewed dataset source and retention policy; synthetic-only fixtures until approval.
2. Versioned annotation handbook, two independent labels, adjudication record, and agreement statistics.
3. Frozen train/dev/test split by source lineage and near-duplicate family to prevent leakage; no source-family overlap across splits.
4. Pre-register false-support and contradiction-miss ceilings. A verifier that exceeds either ceiling is rejected even if aggregate F1 is high.
5. Report confusion matrix, class metrics, false-support, contradiction misses, coverage/selective risk, calibration, latency, cost, and confidence intervals.
6. Compare against abstention and deterministic baselines; no baseline may auto-upgrade provenance to semantic support.
7. Require adversarial slices (negation, actors, units, time, qualifiers, mixed evidence, copied sources, multilingual and injection-bearing excerpts) to meet their own gates.
8. Keep the verifier read-only, tool-free, bounded, auditable, and unable to mutate source records, ACLs, or memory.

## Decision

R91 supplies a deterministic metric calculator for already-labelled JSONL and a protocol for future human evaluation. It does not provide a human-labelled corpus or establish verifier quality. No semantic verification should be enabled from these artifacts alone.
