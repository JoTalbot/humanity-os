# Research: citation-support evaluation input hardening

## Context

The R91 offline scorer evaluates frozen predictions against independently adjudicated labels. Its metrics and epistemic boundary remain unchanged: agreement with labels is not truth, and provenance is not semantic entailment.

This follow-up hardens only the local JSONL ingestion boundary. The scorer must not silently accept ambiguous JSON or consume unbounded input when a user points it at an unintended file.

## Changes

- Reject duplicate object keys at every nesting level with `object_pairs_hook`. Python's default decoder otherwise keeps the last value, making the effective record depend on parser behavior.
- Reject non-standard JSON constants (`NaN`, `Infinity`, and `-Infinity`) so the accepted input remains strict JSON.
- Split JSONL records only on LF (with CRLF tolerated by whitespace trimming), preserving Unicode line-separator characters inside valid JSON strings.
- Read at most 16 MiB plus one sentinel byte before decoding; reject larger datasets without unbounded reads.
- Limit one evaluation run to 100,000 non-empty records.
- Preserve existing schema, label, abstention, confidence, and one-method-version checks.

The byte and record limits are operational safeguards for this offline helper, not product/API limits or claims about production ingestion.

## Regression coverage

Focused tests cover duplicate keys in nested objects, non-standard constants, total-byte overflow, record-count overflow, Unicode line separators inside JSON strings, and existing metric/abstention semantics.

## Validation boundary

No human-labelled or private dataset is included. No claim/evidence text is read by the scorer. No model/provider calls, network access, production verifier, API/schema, dependencies, ACL, memory, runtime, workflow, deployment, or release changes are part of this work.
