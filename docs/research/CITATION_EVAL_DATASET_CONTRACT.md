# Research: human-labelled citation evaluation dataset contract

## Goal

R90 established that citation provenance and semantic support are separate properties, and that token overlap is an unsafe proxy for entailment. The next prerequisite is a small, auditable human-labelled evaluation set. This prototype defines a data contract and structural validator; it does not collect user data, call a model, or make a semantic judgement.

## Dataset record

The JSONL contract `citation-eval/v1` stores one atomic claim per record, exact source excerpts with character offsets for the quoted span, and at least two independent annotations. Labels are limited to `supported`, `contradicted`, `insufficient`, and `mixed`. A disagreement requires an explicit adjudicated label. Unanimous annotations may omit adjudication. The effective label is therefore reproducible from the annotations rather than supplied as an unverified aggregate.

Each annotation includes a pseudonymous annotator ID and a short rationale. The record-level rationale captures fixture provenance or a concise adjudication note. Citation IDs and source_family_id values are opaque local identifiers; the latter groups mirrors, copied passages, and multiple citations derived from the same underlying source. No URL, account identifier, personal data, or full document is required by the format. Every record also carries an opaque claim_template_id and a split (train, dev, or test).

## Structural safety rules

The standard-library validator enforces:

- strict UTF-8 and JSON parsing, duplicate-key rejection, and rejection of NaN/Infinity;
- 2 MiB total input, 32 KiB per line, 10,000 records, and 1..8 evidence excerpts per record;
- exact keys and schema version, bounded text, stable unique case IDs, and unique citation/annotator IDs;
- an opaque source-family lineage ID for every evidence item, plus opaque claim-template ID and explicit dataset split;
- global rejection when one source family or claim template appears in more than one split;
- quote offsets that reproduce the exact quoted text from the stored excerpt;
- at least two annotations, valid labels, non-empty rationales, and adjudication on disagreement;
- at least two distinct citations for a `mixed` label.

These checks establish dataset shape and annotation provenance only. They do not prove that an annotation is correct, that a source is trustworthy, or that a quoted span entails a claim.

## Annotation protocol proposal

1. Split answers into atomic, independently falsifiable claims before annotation. Preserve qualifiers, actors, polarity, units, and temporal scope.
2. Give annotators the same claim and exact evidence excerpts, but hide model identity, baseline prediction, and each other's labels.
3. Require one of the four labels and a concise rationale. Use `insufficient` when evidence does not establish or refute the complete claim; use `mixed` only when distinct evidence materially conflicts.
4. Route disagreement to a third adjudicator. Preserve both original labels and the adjudicated outcome; never overwrite the independent annotations.
5. Assign a stable opaque source_family_id to every excerpt. All mirrors, copied text, derivative pages, and citations from one underlying publication inherit the same family ID. Do not derive family IDs from citation IDs, URLs, or document names at evaluation time.
6. Assign one claim_template_id to semantically templated/near-duplicate claims. The validator rejects a source family or claim template appearing across train/dev/test. Keep dataset access local and minimize excerpts.

## Evaluation metrics

Report per-class precision/recall and macro-F1, false-support rate among claims predicted supported, contradiction miss rate, abstention coverage, and calibration error only when a verifier emits calibrated scores. Include bootstrap confidence intervals and inter-annotator agreement (for example, Cohen's kappa for two annotators, with prevalence caveats). Report counts and class prevalence alongside every rate; do not publish a rate with a zero or tiny denominator as if it were stable.

The safety objective is a predeclared low false-support ceiling with high abstention, not maximum coverage. Thresholds must be chosen on development data and frozen before held-out evaluation.

## Prototype and validation

- `benchmarks/validate_citation_eval_dataset.py` is a dependency-free JSONL validator.
- `benchmarks/fixtures/citation_eval_dataset.synthetic.jsonl` contains three synthetic examples (one per non-mixed class), with explicit source-family, claim-template, and split metadata, and no production or personal data.
- `tests/test_citation_eval_dataset.py` covers consensus, disagreement/adjudication, duplicate keys/IDs, exact quote offsets, mixed-evidence independence, source-family and claim-template split leakage, input bounds, and non-finite JSON numbers.
- Run with `python benchmarks/validate_citation_eval_dataset.py benchmarks/fixtures/citation_eval_dataset.synthetic.jsonl` and the focused pytest file.

This is a structural contract prototype, not a production dataset, semantic verifier, model benchmark, or claim that the sample labels have independent expert validation. No provider, outbound processing, private corpus, production answer flow, API/schema, ACL, memory, runtime, or deployment is involved.
