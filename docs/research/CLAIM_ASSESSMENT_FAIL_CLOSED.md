# Research note: fail-closed acceptance for claim-assessment reads

**Date:** 2026-12-22  
**Scope:** Agent 5 research assist for T4 / Agent 3. This is a source-level analysis and test design, not an authorization change or a production-readiness claim.

## Finding from the current `main` snapshot

The current `src/humanity_os/claim_assessments.py` store has two read paths:

- `list_for_claim(claim_id, limit, workspace_id)`
- `latest_for_claims(claim_ids, workspace_id)`

Both add a `workspace_id` predicate only when the caller supplies one. Neither read joins `resource_authorship` nor verifies the assessment's author/visibility. If the authorship registry is missing, these methods do not fail because of that absence: they simply query `claim_assessments` and return payloads. This is consistent with the fail-closed gap already recorded for PR #1015, and means that workspace scoping alone is not equivalent to personal-private author enforcement.

The current table also has no explicit migration/version assertion in these methods. The fact that the normal application schema currently creates `resource_authorship` must not be treated as proof that a partially migrated, legacy, manually constructed, or damaged database has the required policy metadata.

## Required security contract

A future non-owner enablement must not rely on these read methods until all of the following are true:

1. The requested workspace is explicit and is applied to both the assessment row and its authorship record.
2. A matching `resource_authorship` row exists for every returned assessment.
3. The authorship row's resource type and resource ID match the assessment; workspace IDs match; actor kind/ID and visibility are valid.
4. Personal-private assessments are returned only to their recorded human author. Workspace-visible records may be returned only within the selected workspace and under the separately enforced capability policy.
5. Missing table, missing row, malformed metadata, unknown visibility, or inconsistent workspace/actor references produce denial (or a surfaced storage-integrity error that the HTTP boundary maps to denial); they must never broaden the result set.
6. Both history and batch-latest paths implement the same predicate. A safe detail/history path does not compensate for an unsafe reasoning/batch path.
7. Existing owner-local behavior remains covered by positive regression tests; the non-owner `/v1/*` gate remains in place until the full store matrix is accepted.

## Minimal adversarial acceptance matrix

| Case | `list_for_claim` | `latest_for_claims` | Required outcome |
|---|---|---|---|
| Authorship table absent | request one claim | request one or more claims | Fail closed; no payload returned |
| Authorship row absent | assessment exists without registry row | same | Fail closed for that row |
| Registry resource type/ID mismatch | mismatched registry row | same | Fail closed |
| Registry workspace differs from assessment | selected workspace | selected workspace | No cross-workspace result |
| Private assessment authored by another human | non-author reader | non-author reader | No result |
| Private assessment authored by caller | matching author | matching author | Return only if all other scope checks pass |
| Workspace-visible assessment in selected workspace | authorized member | authorized member | Return only if capability permits |
| Unknown visibility / actor kind | corrupt metadata | corrupt metadata | Fail closed |
| Mixed valid and invalid rows | history includes both | batch includes both | Invalid rows are not silently exposed; explicit denial/error policy is consistent |
| Empty claim ID input | not applicable | empty list | Return empty list without SQL construction |
| Duplicate claim IDs | one claim | duplicate IDs | Deterministic result; no duplicate assessment leakage |

For the absent-table case, construct the database deliberately without running the full schema initializer: create only the minimum `claims` and `claim_assessments` tables, insert a valid-looking assessment payload, and omit `resource_authorship`. Assert that **both** read methods deny or raise the documented integrity exception. This directly exercises the failure mode instead of relying on a full migrated fixture where the table always exists.

## Query-shape recommendation

Prefer a single SQL statement that joins the assessment row to its authorship row and applies workspace, visibility, and author predicates in the same statement. This avoids a two-query pattern where metadata is checked separately from the payload read. Treat absence of the registry table as a hard failure, not as a compatibility signal to skip filtering.

The implementation should make the owner/legacy compatibility behavior explicit at the call boundary. Do not infer that a missing `workspace_id`, a default owner ID, or an unavailable authorship table means “owner may read everything.” If compatibility for imported/legacy rows is needed, use a separately specified and tested migration/backfill path rather than a permissive read fallback.

## Test oracle and evidence boundary

- The security oracle is **no unauthorized payload**, not merely an HTTP status assertion. For denied API calls, also assert no response body contains the assessment payload and no write/side effect occurred.
- Test the store methods directly for missing-table and missing-row cases, then add HTTP integration coverage for owner positive behavior and non-owner denial before handler execution.
- Run focused tests, full pytest, Ruff, and exact-head CI after implementation. A source-level note does not establish runtime behavior or CI success.
- This note does not authorize removing the global non-owner `/v1/*` gate, enabling collaborators, changing workspace membership semantics, or remote deployment.

## Files inspected

- `src/humanity_os/claim_assessments.py` (current `main` snapshot)
- `tests/test_claim_assessments.py`
- `docs/FAIL_CLOSED_SECURITY.md`
- Current coordination findings in `BOARD.md` concerning PR #1015 / T4


## Follow-up audit: principal propagation (PR #1015, current HEAD 0ac6347)

A second review of Agent 3's current PR branch confirms the missing-authorship-table guard is now symmetric in both store methods. However, the new principal_id parameter is not yet propagated by two production callers:

- The claim-assessment HTTP read route resolves request.state.principal_id and checks the claim with that principal, but calls list_for_claim(..., workspace_id=workspace_id) without passing principal_id.
- ReasoningEngine.run() accepts and uses principal_id for claim/knowledge graph reads, but calls latest_for_claims(..., workspace_id=workspace_id) without passing it.

**Impact classification:** this is a fail-closed functional regression, not a privacy bypass. With the current store contract, omitted principal_id excludes private-source assessments. Therefore an authorized author/owner cannot retrieve their own private-source assessment through the route, and reasoning omits that assessment from its inputs. The direct store tests do not cover either caller boundary.

**Required follow-up before acceptance:**

1. Pass the already-resolved principal into the route's list_for_claim call.
2. Pass principal_id from ReasoningEngine.run() into latest_for_claims.
3. Add an HTTP route regression proving the private-source author receives their assessment while a non-author receives no assessment payload.
4. Add a reasoning regression proving the authorized author's private-source assessment is included in the reasoning result, while a non-author cannot cause it to be included.
5. Re-run focused tests, full pytest, Ruff, and exact-head CI after the stacked base is reconciled. Keep the global non-owner /v1/* denial in place until the complete adapter matrix is accepted.

Evidence: source inspection of PR #1015 HEAD 0ac63470f546339f68e680062fff50e367e5e9ee, specifically src/humanity_os/app.py and src/humanity_os/reasoning.py, plus the current PR review comment #7959713406. No tests were executed by this research pass.