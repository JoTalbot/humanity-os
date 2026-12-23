# Offline citation evaluation fixture

**Status:** research prototype, deterministic and network-free  
**Corpus:** `citation-eval-v1`

## Purpose

This fixture operationalizes the next experiment from
`research/CITATION_VERIFICATION_BOUNDARIES.md`: validate claim/passage
records and measure a separately supplied evaluator's labels without invoking
a provider or changing HUMANITY ONE's runtime trust model.

The evaluator does **not** decide whether a claim is true, infer entailment,
or generate predictions. The corpus labels are hand-authored research
expectations, not production annotations or a calibrated gold standard.

## Contents

- `research/fixtures/citation_eval_v1.jsonl`: ten small, synthetic cases.
- `benchmarks/evaluate_citation_corpus.py`: schema/hash validation and
  optional scoring of externally supplied prediction JSONL.

The cases cover direct support, unsupported claims, partial support, polarity,
scope, time, source disagreement, prompt injection, stale evidence, and quote
distortion. All passages are synthetic and contain no user data.

## Run

From the repository root:

```sh
python benchmarks/evaluate_citation_corpus.py
```

The default run validates the corpus and prints class/label counts. To score a
future model or human review export, provide a separate JSONL file with exactly
one `{"case_id":"…","predicted_label":"…"}` record per corpus case:

```sh
python benchmarks/evaluate_citation_corpus.py --predictions /path/to/predictions.jsonl
```

Allowed labels are `supported`, `partially_supported`, `unsupported`,
`contradicted`, `insufficient_context`, and `review_required`. Prediction
coverage must be complete: unknown, duplicate, or missing case IDs fail
closed.

## Metrics and interpretation

When predictions are supplied, the tool emits a confusion matrix and the
false-support rate:

`false_support_rate = non-supported cases predicted as supported / all cases
whose expected label is not supported`.

This metric is intentionally prominent because false claims of support are
more harmful than conservative abstention. It is not a release threshold:
ten synthetic examples are far too small and unrepresentative for that.

The report also gives class-conditioned expected-label counts. It does not
collapse provenance, freshness, semantic support, and prompt-injection
resistance into one accuracy number.

## Integrity and safety properties

- SHA-256 is recomputed over each exact UTF-8 passage and compared with the
  fixture value before evaluation.
- No network, provider, subprocess, database, filesystem mutation, or
  production module import is performed.
- Input validation rejects malformed JSONL, duplicate IDs, unknown labels,
  missing prediction coverage, and hash mismatches.
- A prompt-injection passage is inert fixture text; it is never interpreted as
  an instruction.
- The `stale_source` case is only a taxonomy example. It does not exercise the
  production post-generation re-fetch path. A separate mutation/integration
  test is still needed to verify changed/deleted chunk rejection under
  provider-latency races.

## Limits and next steps

The expected labels are single-author synthetic labels. Before using this for
model comparison, create a larger versioned corpus with independent human
annotators, adjudication, document-family holdouts, and pinned rubric/model/
prompt versions. Report per-class precision/recall and confidence intervals.
Do not use this fixture to enable semantic review by default or to produce a
user-facing truth score.
