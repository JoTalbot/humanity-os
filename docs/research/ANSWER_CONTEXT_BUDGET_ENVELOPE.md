# Answer-context whole-chunk budget envelope

## Question

Can a schema-valid `max_context_chars` value be too small to admit any
retrieved source chunk, even when matching documents exist?

## Source audit

On the inspected `main` HEAD, `AnswerContextRequest.max_context_chars`
accepts values from 128 through 12,000. `DocumentStore` chunks text at a
maximum `CHUNK_SIZE = 1,200` characters (with overlap and newline-aware
boundaries). `AnswerContextBuilder.build()` preserves complete excerpts:
when adding a candidate would exceed the budget, it records
`reason="context_budget"` and continues; it does not truncate the excerpt.

Therefore a request with a valid 128-character budget and a matching 1,200
character chunk can return `status="context_only"` with no sources. This is
not a data leak or a broken integrity check: it follows the explicit
whole-chunk policy. Existing tests verify whole-chunk omission at the budget
boundary, but do not establish a useful minimum budget for every chunk
distribution.

## Probe

`benchmarks/probe_answer_context_budget_envelope.py` models the current
selection order with full-size, mixed-size, and short-chunk profiles. It sweeps
valid API budgets and reports selected chunks, selected characters, and
context-budget omissions. The model retains whole chunks and the current
max-chunk/per-document limits.

Run:

```sh
python benchmarks/probe_answer_context_budget_envelope.py
```

Optional custom sweep:

```sh
python benchmarks/probe_answer_context_budget_envelope.py --budgets 128 512 1200 2400 8000
```

## Interpretation and limits

- A budget below every matching chunk length necessarily selects zero chunks.
- With mixed chunk lengths, the builder can skip an oversized candidate and
  still admit later smaller candidates; it does not stop at the first miss.
- Increasing the budget changes how many complete chunks fit, but does not
  guarantee a non-empty context unless at least one matching chunk fits.
- The probe is a deterministic selection model, not a production retrieval,
  API, latency, or corpus measurement. It does not model search ranking,
  workspace/authorship predicates, actual parser boundary distributions, or
  provider answer quality.

## Recommendation

Keep complete-chunk inclusion and source hashes/offsets intact. Do not silently
truncate source excerpts: that would require a distinct, explicitly modeled
citation range and verification contract. Consider documenting the minimum
budget behavior in the API and client UX, or exposing an explicit
`no_chunk_fits_budget` diagnostic distinct from ordinary no-match results.
Before changing the contract, add tests using real chunker output at the
128-character lower bound and representative newline/overlap boundaries.

No production change is proposed by this research batch.
