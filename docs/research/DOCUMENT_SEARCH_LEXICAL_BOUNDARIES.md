# Document search lexical matching boundaries

## Question

What matching contract does the current `DocumentStore.search()` implement, and
which edge cases differ from a whole-token, all-query-terms interpretation?

## Source audit

At the inspected main source revision, `DocumentStore.search()`:

1. applies `casefold()` to the query;
2. extracts tokens with Python regex `[\\w-]{2,}`;
3. keeps only the first 12 extracted terms;
4. scans chunks in document-recency / chunk-ordinal order; and
5. accepts a chunk when every retained term is a substring of the case-folded
   excerpt (`all(term in normalized_excerpt for term in terms)`).

The implementation is therefore deterministic lexical substring filtering,
not whole-token matching, phrase matching, relevance ranking, or semantic
retrieval. It preserves Unicode word characters and hyphens in tokens. Query
terms shorter than two characters are omitted; a query yielding no terms raises
`ValueError`.

## Probe

Run:

```sh
python benchmarks/probe_document_search_lexical_boundaries.py
```

The standard-library probe mirrors the current tokenizer, first-12 cap, and
substring predicate. It compares results with a deliberately stricter
whole-token baseline that considers all extracted query terms.

Executed fixtures:

| Case | Production-shaped result | Whole-token comparison | Finding |
|---|---:|---:|---|
| `art` in `partial` | match | no match | substring collision |
| 13 terms, only first 12 present | match | no match | 13th term is ignored |
| `C++` | error: no terms | error: no terms | punctuation/one-character query has no searchable token |
| `CAFÉ` vs `café` | match | match | Unicode casefold works for this fixture |
| `state-of-the-art` | match | match | hyphenated token retained |
| `alpha alpha` vs one `alpha` | match | match | duplicate query term adds no constraint |

## Interpretation

Two concrete semantic boundaries are established by the fixtures:

- A short query term can match inside a larger word. This may broaden results
  beyond a user expectation of whole-word matching.
- Queries with more than twelve extracted terms are silently truncated. A
  chunk missing a later term can still qualify if it contains the first twelve.

The probe also documents intentional/observable normalization boundaries:
Unicode casefolding, hyphen retention, omission of one-character tokens, and
the no-token error. No assumption is made that whole-token matching is the
desired product contract.

## Adoption questions

Before changing production behavior, product/retrieval owners should decide:

- whether substring matching is intentional for partial-term discovery;
- whether silently ignoring terms after the twelfth is acceptable, or should
  instead be rejected/ surfaced in response metadata;
- whether punctuation-heavy or short-token queries need a distinct policy; and
- which representative query corpus and relevance labels should define
  precision/recall acceptance.

A production change should include tests for token boundaries, Unicode,
hyphenation, punctuation-only queries, and over-limit queries, plus an
end-to-end source-context regression. This research does not recommend a
specific replacement policy.

## Evidence boundary

- The source audit is against the current `documents.py` search implementation.
- The checked-in probe was executed in the available Python runtime; all six
  deterministic fixtures produced the documented outcomes.
- This is not corpus-level retrieval evaluation, SQLite performance evidence,
  API latency evidence, or proof of a user-facing incident.
- No production code, tests, schema, dependencies, auth/ACL, CI workflows, or
  retrieval policy changed.
