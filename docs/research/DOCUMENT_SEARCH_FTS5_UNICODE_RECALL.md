# FTS5 trigram: Unicode candidate-recall counterexamples

Date: 2026-12-23  
Scope: research-only differential probe; no production code or schema changes.

## Question

Does an SQLite FTS5 trigram candidate index preserve the observable result set of
`DocumentStore.search()` when its final Python predicate is retained?

The production predicate extracts up to 12 terms with
`re.findall(r"[\\w-]{2,}", query.casefold())`, then requires every term to
occur as a substring of `chunk.content.casefold()`. A final Python post-filter
can remove false positives from FTS candidates, but cannot restore a true match
that the FTS candidate selector omitted.

## Reproduction

Run:

```sh
python benchmarks/probe_document_search_fts5_unicode_recall.py
python benchmarks/probe_document_search_fts5_unicode_recall.py --strict
```

The probe uses an in-memory SQLite database, the FTS5 trigram tokenizer, the
same term extraction expression as the production method, and a deterministic
10-case corpus. The `--strict` mode exits 2 when candidate recall differs from
the reference result set. It exits 3 if the SQLite build lacks FTS5 trigram.

## Observed result

Executed in Python 3.13.5 / SQLite 3.46.1:

- 10 differential cases.
- 3 ordered-result mismatches.
- 0 false positives after the final Python guard.
- 3 false negatives in FTS candidate retrieval:
  - `Straße` matches query `strasse` under Python `casefold()`, but FTS5
    trigram does not return the row.
  - `MAẞE` / `Maße` matches `masse` under Python `casefold()`, but FTS5
    trigram omits the row.
  - The Unicode ligature `ﬃ` matches `ffi` under Python `casefold()`, but
    FTS5 trigram omits the row.
- ASCII partial-token, quoted punctuation, hyphenated token, accented uppercase,
  Cyrillic case, Greek two-character fallback, and combining-mark control cases
  matched in this corpus.

The mismatch is not a false-positive problem. The Python post-filter is
insufficient because candidate recall is already lost before the guard runs.

## Decision

**Do not transparently replace the current substring scan with FTS5 trigram.**
The current candidate strategy is not semantically equivalent for Unicode
case-fold expansions. A production implementation would need a proven
recall-preserving design, for example a separately stored/indexed canonical
casefold representation with carefully defined normalization and atomic
maintenance, or a conservative scan fallback. Neither design is validated here.

Any follow-up must also preserve workspace predicates inside authoritative SQL,
document ordering, result limits, create/delete/import/restore consistency,
rebuildability, and behavior on SQLite builds without FTS5. FTS must never become
an authorization boundary.

## Evidence limits

This is a deterministic counterexample, not an exhaustive Unicode proof, a
file-backed benchmark, or a production workload measurement. It does not measure
index storage, write amplification, WAL behavior, migrations, concurrent
writers, multi-chunk distributions, or performance on production hardware.
No production change or performance claim is made.
