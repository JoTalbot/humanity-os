# Review and integration gate — humanity-os

The merge gate distinguishes **mechanical evidence** from an **independent
review**. A checksum is not an identity credential, and a comment saying
`PASS` is not an approval. These distinctions are enforced in
`ops/review/review_gate.py`.

## What can satisfy the formal-review gate

A pull request requires a review of one of two kinds.

### 1. A GitHub `APPROVED` review — the strongest form

A real GitHub review with all of these properties:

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

### 2. A signed review record

A `humanity-os:review-verdict` marker that carries an **Ed25519 signature**
made with a key listed in `ops/review/trusted_reviewers.json`.

The signature covers the record content *and* its digest, so a signed record
cannot be transplanted onto another verdict, another head SHA or another
reviewer. The trusted public keys are committed to the repository, so any
agent can verify a signed record without trusting the prose around it, and
the set of accepted signers is auditable in the version history.

The private keys live outside the repository — the owner-side gate keeps its
key on the machine that runs the gate, mode `600`, and it is never committed.
A test in `tests/test_review_protocol.py` fails the build if private key
material ever appears in the tree.

The registry is the trust anchor, so it is deliberately narrow:

- A record signed by a key that is **not** in the registry opens nothing.
- A record signed by a key that is **retired** opens nothing. Retired keys stay
  in the registry so that the records they signed remain verifiable for audit,
  but they no longer carry authority.
- A record whose signature does not verify opens nothing.
- An **unsigned** record opens nothing, whatever verdict it claims.
- Of the records bound to the head, the **newest** one decides: a later signed
  `FAIL` overrides an earlier signed `PASS`.
- A record bound to a different head SHA opens nothing. A push changes the
  head SHA and invalidates every approval tied to the previous head.

## Mechanical evidence records

The `humanity-os:review-verdict` marker produced by
`ops/review/review_protocol.py` is a portable evidence note. It binds a
reported verdict to a PR number and head SHA and includes an unkeyed SHA-256
integrity digest.

That digest detects accidental or later edits to the record. It does **not**
authenticate its author: anyone who can write a comment can compute the same
digest and claim any reviewer name. Therefore:

- An unsigned marker with `verdict=PASS` is not an independent approval.
- A COMMENTED review containing an unsigned marker is not an independent
  approval.
- A marker authored by the PR author is not an independent approval.
- A record is useful for audit context only; the merge gate relies either on
  GitHub's authenticated `APPROVED` review metadata or on a signature that
  verifies against the trusted registry.

The helper `ops/review/make_record.py` can still generate evidence notes for
the PR timeline, and can sign them with `--sign-key`. Do not describe an
unsigned note as a signature or an approval.

## Other required merge gates

A PR is mergeable only when every required gate passes:

| Gate | Requirement |
|---|---|
| Exact-head CI | Every check on the current head is complete and successful; no checks is not a pass. |
| Mergeability | GitHub does not report conflicts or a blocked/dirty merge state. |
| Ancestry | The branch is reconciled with current `main` within the configured behind limit. |
| Ruff | The entire repository is scanned. Ruff exit codes other than 0 (clean) or 1 (findings) fail closed; stdout must be valid JSON. Absolute and relative filenames are normalized against the same worktree root. New findings are compared by repository-relative path, code, and message. |
| Formal review | Either a non-author GitHub `APPROVED` review on the exact head, or a signed record from the trusted registry bound to the exact head. |

A push changes the head SHA and invalidates approvals tied to the previous
head. A stale review cannot authorize a newer commit.

## Operational commands

```bash
python ops/review/review_gate.py --all --dry-run
python ops/review/review_gate.py 2792 --dry-run
python ops/review/review_gate.py 2792 --merge
```

The gate may post a mechanical evidence note. A COMMENTED submission is only
an audit artifact; it does not satisfy the formal-review requirement by
itself. With a second reviewer token, the tool can submit a real APPROVED
review, but the gate still verifies the resulting GitHub review state,
reviewer identity, and exact head before it can pass.

The owner-side gate signs its own record with the key at
`REVIEW_GATE_KEY` (default `<triage root>/review_gate_key.pem`); the
matching public key must be listed in `ops/review/trusted_reviewers.json` for
that record to open the gate.

## The signing key

The key is the trust anchor, so it is managed explicitly by
`ops/review/rotate_signing_key.py`:

```bash
python ops/review/rotate_signing_key.py --check
python ops/review/rotate_signing_key.py --rotate --key-out /path/to/key.pem
```

`--check` verifies that the private key exists, lives outside the repository
tree, is readable by nobody but its owner (mode `0600`), matches a key in the
trusted registry, and that the registry holds no private key material. It
exits non-zero when anything is wrong, so it can serve as a fail-closed
precondition of the merge queue.

`--rotate` generates a new Ed25519 key, writes the private half with mode
`0600` outside the repository, and prints the updated registry. The registry
is deliberately **not** written into the repository directly: the operator
commits the printed registry through a pull request, so every change of the
trust anchor is reviewed and auditable in the version history. The previous key
is kept with status `retired`, which drops its authority immediately while
keeping the records it signed verifiable.

### What the signature does and does not prove

It proves that the record was produced by the holder of the corresponding
private key, and that its content, digest, verdict and head SHA were not
altered afterwards. It therefore defeats a forged marker, a tampered verdict
and a transplanted approval.

It does not prove that a human read the diff, and it does not separate the
operator of the merge queue from the holder of the key. In this repository
the key is held by the owner-side gate that the owner delegated the queue to,
so the record is attributable to that delegated role. A repository with a
second GitHub identity gets the stronger form instead: a real `APPROVED`
review, which is checked first.

Tests for the shared record format and review gate live in
`tests/test_review_protocol.py`.
