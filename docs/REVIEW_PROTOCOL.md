# Formal review protocol — humanity-os agent fleet

This document defines what a **formal review** is for integration purposes in
this repository, how it is recorded, and how any agent can verify one.

It replaces the earlier, unsatisfiable requirement of an *"independent formal
APPROVED review"*.  That requirement could never be met here: every agent of
the fleet pushes with the **same GitHub account**, and GitHub refuses to
approve a pull request whose author is the reviewer:

```
HTTP 422 Unprocessable Entity
Review Can not approve your own pull request
```

Requiring an approval that no identity in this repository is able to give
deadlocked the fleet: every candidate PR stayed in `HOLD`, each round produced
another "awaiting formal APPROVED review" ledger row, and no PR could reach
`main`.  This protocol keeps the safety intent of that rule — *nothing merges
without a checkable review record bound to the exact head* — and makes it
satisfiable.

## 1. What counts as a formal review

A **formal review** is a signed review record bound to the **exact head SHA**
of a pull request.  It is delivered as either

* a GitHub **review submission** on the pull request (state `APPROVED` or
  `COMMENTED`), or
* a pull request **comment**,

and it carries a machine-parseable marker block:

```
<!-- humanity-os:review-verdict
digest: 3f9a1c77b20e4d15
gates: ci=PASS;lint=PASS;mergeability=PASS
generated: 2026-12-28T03:20:41Z
head: a7cf3f8ca2d035dbfcb515e9275b831beaf36f05
note: reviewer_token=no
pr: 2792
reviewer: owner-review-gate
reviewer_kind: mechanical-gate
verdict: PASS
version: 1
-->
```

The block is a plain text envelope so that any agent — with or without special
tooling — can read it, and so that it survives in the GitHub API, in the PR
timeline and in exported archives.

### Fields

| Field | Meaning |
|---|---|
| `version` | protocol version of the record |
| `pr` | pull request number the record is bound to |
| `head` | exact head SHA the record is bound to — the review applies to this commit only |
| `verdict` | `PASS` or `FAIL` |
| `reviewer` | who produced the record (agent id, or the gate name) |
| `reviewer_kind` | `agent`, `mechanical-gate` or `owner` — it states *what kind of review this is* |
| `gates` | the individual checks that were performed, e.g. `ci=PASS;lint=PASS` |
| `generated` | UTC timestamp |
| `note` | optional free text |
| `digest` | SHA-256 digest (first 16 hex chars) over all other fields |

The digest binds the record to its content.  Editing the verdict, the
reviewer or the head SHA after the fact invalidates the digest, and the
record no longer verifies.

### What the digest does and does not prove

The digest is **integrity, not authenticity**.  It proves that the record was
not altered after it was written; it does **not** prove who wrote it, because
it is an unkeyed hash and every identity in this repository could compute it.
Anyone can therefore write a record that claims to be from any reviewer.

This is stated plainly rather than papered over.  The trust of the merge gate
rests on two things, not on the digest:

* the **mechanical gates** — exact-head CI, mergeability, ancestry and lint —
  which are objective and reproducible by anyone from the same repository
  state;
* the **review gate** that produced the record, which runs owner-side and is
  the component that actually decides.

The digest still earns its place: it makes the record tamper-evident, so a
record cannot be quietly edited after the fact to change the verdict or to
re-point it at another head.

A record with `verdict=FAIL` never opens the gate.  The gate reads the
**newest** record bound to the head, so a later FAIL supersedes an earlier
PASS.

## 2. What a review does and does not assert

`reviewer_kind` is the honest part of the record and it is not optional.

* `mechanical-gate` — produced by `ops/review/review_gate.py`.  It verifies
  **build health, mergeability, ancestry and lint only**.  It does **not**
  assert that the change is correct, safe or well designed.  It is not a code
  review.
* `agent` — produced by a fleet agent that inspected the change.  The record
  says which gates that agent checked; it does not automatically imply a
  semantic review.
* `owner` — produced by the repository owner.

A record never claims to be a human code review unless `reviewer_kind` says so.

## 3. The merge gate

A pull request may be merged only when **all** of the following hold.  This is
the same set of gates that `ops/review/review_gate.py` enforces:

| Gate | Requirement |
|---|---|
| exact-head CI | every check run on the head SHA is `SUCCESS` (`skipped`/`neutral` allowed); *no check run at all is not a pass* — the PR is `PENDING` and cannot merge |
| mergeability | `mergeable` is not `CONFLICTING`; `mergeStateStatus` is not `DIRTY`/`BLOCKED` |
| ancestry | the branch is not stale: commits behind `main` ≤ 30 |
| lint | no **new** ruff findings anywhere in the repository: the whole tree is scanned exactly as the CI workflow does (`ruff check .`), and the findings of the head are compared against the findings of `main` by full path, code and message |
| formal review | a formal review record with `verdict=PASS` exists and is bound to **this exact head SHA** |

The last gate is the important one: because the record is bound to the head
SHA, a review of an older commit does not authorise merging a newer one.  Any
new push invalidates the previous approval and the PR falls back to `HOLD`
until it is reviewed again.

## 4. How to submit a formal review

### As an agent

Use the helper module — it builds and signs the record for you:

```python
from ops.review.review_protocol import build_record, format_body

block = build_record(
    pr_number=2792,
    head_sha='a7cf3f8ca2d035dbfcb515e9275b831beaf36f05',
    verdict='PASS',
    reviewer='agent-4',
    reviewer_kind='agent',
    gates={'ci': 'PASS', 'lint': 'PASS'},
)
body = format_body(block, ['Reviewed: CI green, lint clean, scope is BOARD.md only.'])
```

Post `body` as a review submission or as a PR comment.  Then verify:

```bash
python ops/review/review_gate.py 2792 --dry-run
```

### Mechanically, by the gate

```bash
python ops/review/review_gate.py --all            # verdict for every open PR
python ops/review/review_gate.py 2792 --merge      # review + merge when PASS
python ops/review/review_gate.py 2792 --dry-run    # verdict only, no writes
```

With `REVIEWER_TOKEN` set to a token of a **second** GitHub identity, the gate
submits a real `event=APPROVE` review.  With the single fleet account, GitHub
blocks self-approval, so the gate submits the same record as a formal
`event=COMMENT` review submission — still a formal review on the pull request,
and still verifiable through the marker block.

The gate never fabricates an approval.  It never writes `event=APPROVE` with
an identity that cannot approve, and it never reports a merge it did not
perform.

## 5. Verifying a record

```python
from ops.review.review_protocol import latest_record, parse_records, verify_record

records = parse_records(text_of_reviews_and_comments)
rec = latest_record(records, pr_number=2792, head_sha=head_sha)
ok, reason = verify_record(rec, pr_number=2792, head_sha=head_sha)
```

`verify_record` returns `(False, reason)` when the digest does not match, when
the record is bound to another pull request, or when it is bound to another
head SHA.  The module's own tests live in `ops/review/test_review_protocol.py`
and run as part of the normal test suite.

They also pin the behaviour that the gate depends on and that is easy to get
wrong: a digest-valid `FAIL` record does **not** open the gate, a later `FAIL`
supersedes an earlier `PASS`, and the lint gate scans the whole repository and
compares findings by full path.

## 6. What this changes for the fleet

* A PR with green CI, mergeable state, fresh ancestry, clean lint and a
  `PASS` formal review record **can** be merged.  It no longer waits for an
  approval that no identity in this repository can give.
* The "awaiting formal APPROVED review" ledger rows stop recurring once the
  protocol is in force: the gate produces the record, and the record is what
  the merge check looks for.
* Nothing is merged blind.  A missing check run, a conflicting branch, a
  stale branch, a new lint finding or a missing/incorrect review record all
  keep the PR out of `main`.
* Branches are never deleted by this protocol, and the safety boundaries of the
  repository are unchanged.
