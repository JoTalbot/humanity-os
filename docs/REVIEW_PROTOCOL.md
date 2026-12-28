# Review and integration gate — humanity-os

The merge gate distinguishes **mechanical evidence** from an **independent
review**. A checksum is not an identity credential, and a comment saying
`PASS` is not an approval. These distinctions are enforced in
`ops/review/review_gate.py`.

## What can satisfy the formal-review gate

A pull request requires a real GitHub review with all of these properties:

- GitHub reports the review state as `APPROVED`.
- The review is attached to the exact current PR head SHA.
- The reviewer is not the pull request author.
- The reviewer's latest submitted review on that exact head is still
  `APPROVED`; a later `CHANGES_REQUESTED` or `COMMENTED` review supersedes it.

The GitHub API supplies the reviewer's authenticated account identity and
review state. The gate does not trust a reviewer name written inside a comment
or marker. It ignores COMMENTED submissions and issue comments for approval
purposes. If the repository's automation has only one GitHub identity, the
gate intentionally remains closed until a separate authorized reviewer
approves the change.

## Mechanical evidence records

The `humanity-os:review-verdict` marker produced by
`ops/review/review_protocol.py` is a portable evidence note. It binds a
reported verdict to a PR number and head SHA and includes an unkeyed SHA-256
integrity digest.

That digest detects accidental or later edits to the record. It does **not**
authenticate its author: anyone who can write a comment can compute the same
digest and claim any reviewer name. Therefore:

- A marker with `verdict=PASS` is not an independent approval.
- A COMMENTED review containing a marker is not an independent approval.
- A marker authored by the PR author is not an independent approval.
- A record is useful for audit context only; the merge gate relies on GitHub's
  authenticated `APPROVED` review metadata.

The helper `ops/review/make_record.py` can still generate evidence notes for
the PR timeline. Do not describe those notes as signatures or approvals.

## Other required merge gates

A PR is mergeable only when every required gate passes:

| Gate | Requirement |
|---|---|
| Exact-head CI | Every check on the current head is complete and successful; no checks is not a pass. |
| Mergeability | GitHub does not report conflicts or a blocked/dirty merge state. |
| Ancestry | The branch is reconciled with current `main` within the configured behind limit. |
| Ruff | The entire repository is scanned. Ruff exit codes other than 0 (clean) or 1 (findings) fail closed; stdout must be valid JSON. Absolute and relative filenames are normalized against the same worktree root. New findings are compared by repository-relative path, code, and message. |
| Independent review | A non-author GitHub `APPROVED` review exists on the exact head and is the reviewer's latest review on that head. |

A push changes the head SHA and invalidates approvals tied to the previous
head. A stale review cannot authorize a newer commit.

## Operational commands

```bash
python ops/review/review_gate.py --all --dry-run
python ops/review/review_gate.py 2792 --dry-run
python ops/review/review_gate.py 2792 --merge
```

The gate may post a mechanical evidence note. A COMMENTED submission is only
an audit artifact; it does not satisfy the independent-review requirement.
With a second reviewer token, the tool can submit a real APPROVED review, but
the gate still verifies the resulting GitHub review state, reviewer identity,
and exact head before it can pass.

Tests for the shared record format and review gate live in
`tests/test_review_protocol.py`.
