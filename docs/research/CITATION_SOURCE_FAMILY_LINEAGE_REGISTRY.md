# Research: citation source-family lineage registry

Status: research-only structural prototype. The registry validates curator-supplied lineage assertions; it does not discover provenance or prove source independence.

## Problem

Citation-evaluation schema v2 adds opaque `source_family_id` values and prevents a family from crossing train/dev/test splits. This closes a structural leakage path only if family assignment is correct. Two mirrors can still be assigned different family IDs by mistake or manipulation. A validator cannot infer common origin from opaque IDs alone.

## Proposed two-layer model

Keep the evaluation record compact and keep provenance evidence in a separate, versioned registry:

- **Artifact**: one captured publication/page/document representation, with an opaque artifact ID, a content SHA-256 digest, an evidence reference, and a curator-assigned relation.
- **Source family**: the underlying publication or originating work. A family has exactly one canonical root artifact.
- **Derivation edge**: mirror, copy, or derivative artifact points to one or more parent artifacts in the same family.
- **Citation binding**: the pair (case ID, citation ID) resolves to exactly one artifact in the registry. The dataset's source_family_id must equal the bound artifact's family.

The prototype uses `citation-lineage/v1` with four relation values: `canonical`, `mirror`, `copy`, and `derivative`. Every non-canonical artifact must have a parent; all derivation chains must terminate at exactly one canonical root. Cycles, missing parents, cross-family edges, duplicate bindings, unused bindings, and dataset/registry family mismatches fail closed.

## Why the graph is deliberately conservative

A mirror can have a different URL and byte digest while still belonging to the same family. A translated or summarized derivative may also remain dependent on the original publication for corroboration purposes. Therefore neither URL equality nor content-hash equality defines independence. Hashes identify captured bytes; curator-reviewed lineage edges identify asserted derivation.

Multiple parents are allowed only when the curator can justify that the artifact is a derivative of all parents. Such a node does not create an independent source family. A family has one canonical root so a chain cannot silently branch into unrelated origins.

## Trust and governance boundary

The registry is an auditable assertion layer, not an oracle:

1. A curator must cite a stable evidence reference for every artifact and explain the relation decision in an external review record.
2. Family merges/splits are versioned changes; do not silently rewrite historical IDs after labels or evaluation results exist.
3. Dataset split assignment must operate on the transitive family closure, not citation IDs, URLs, hostnames, or content hashes.
4. A source-family ID is not proof of publisher ownership, editorial independence, or factual reliability.
5. Independent corroboration requires a separate editorial/ownership assessment. Two genuinely separate outlets can syndicate the same wire copy; conversely, two pages on one domain can be independently authored.
6. The registry must not contain full source documents or personal data. Store opaque evidence references and minimal digests only.

## Prototype

- `benchmarks/validate_citation_source_lineage.py` validates a registry against a JSONL citation dataset.
- `benchmarks/fixtures/citation_source_lineage.synthetic.json` and `citation_source_lineage.synthetic.jsonl` provide a tiny synthetic graph with one mirror and two source families.
- `tests/test_citation_source_lineage.py` covers valid bindings, mirror ancestry, missing parents, cycles, cross-family edges, duplicate canonical roots, family mismatches, missing/duplicate/unused bindings, malformed digests, duplicate JSON keys, and non-finite JSON numbers.

Run:

```sh
python benchmarks/validate_citation_source_lineage.py benchmarks/fixtures/citation_source_lineage.synthetic.json benchmarks/fixtures/citation_source_lineage.synthetic.jsonl
pytest -q tests/test_citation_source_lineage.py
```

## Limits and next acceptance gates

This prototype does not fetch sources, verify hashes against live content, identify mirrors, cluster documents, infer publisher ownership, or prove curator assertions. It has no production integration and must not be used to auto-label semantic support or source independence. Before adoption, add an independently reviewed curation workflow, registry revision/signature policy, cross-split integration with citation-eval/v2, and a blind human audit measuring family-split precision/recall. Until then, treat family IDs as human-reviewed metadata and mixed-source labels as unverified when lineage is uncertain.
