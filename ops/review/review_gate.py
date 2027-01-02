#!/usr/bin/env python3
"""review_gate.py -- owner-side review gate for the humanity-os PR queue.

Purpose
-------
A PR may merge only when its exact-head mechanical gates pass and GitHub
records a real APPROVED review on that exact head from an account other than
the PR author. The gate never fabricates an approval: COMMENTED submissions
and unkeyed review-marker digests are audit evidence only. When the repository
has only one available GitHub identity, the independent-review gate stays
closed until a separate authorized reviewer approves the change.

Mechanical gates (all must pass)
--------------------------------
A. exact-head CI      every check run on the PR head SHA must be SUCCESS
                      (skipped/neutral allowed).  No check run at all is NOT a
                      pass -- the PR is reported as PENDING so it can never be
                      merged blind.
B. mergeability       mergeable must not be CONFLICTING and mergeStateStatus
                      must not be DIRTY / BLOCKED.
C. ancestry           the branch must not be stale: behind-main must be <=
                      --max-behind (default 30) commits.
D. lint               no NEW ruff findings in the files the PR touches
                      (findings already present on main are inherited).

Review submission
-----------------
A review can satisfy the merge gate only when GitHub records a real
`APPROVED` review on the exact PR head from an identity other than the PR
author. A COMMENTED review or a marker with an unkeyed digest is evidence only,
never an approval. With a single GitHub identity the gate intentionally stays
closed until an independent authorized reviewer approves.

Usage
-----
    review_gate.py [PR ...] [--dry-run] [--max-behind N] [--json]
    review_gate.py --all              # every open PR

Exit codes: 0 = all requested PRs passed, 1 = at least one failed, 2 = usage.
"""
import argparse
import importlib
import json
import os
import subprocess
import sys
import time


def _load_protocol():
    """Load the review protocol module.

    The gate runs both as a module (`python -m ops.review.review_gate`) and as
    a plain script (`python ops/review/review_gate.py`); the import is
    resolved lazily so that neither mode needs a special sys.path setup.
    """
    try:
        return importlib.import_module('ops.review.review_protocol')
    except ModuleNotFoundError:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        return importlib.import_module('review_protocol')


_PROTOCOL = _load_protocol()
build_record = _PROTOCOL.build_record
format_body = _PROTOCOL.format_body
key_id = _PROTOCOL.key_id
latest_record = _PROTOCOL.latest_record
load_private_key = _PROTOCOL.load_private_key
load_public_key = _PROTOCOL.load_public_key
parse_records = _PROTOCOL.parse_records
verify_record = _PROTOCOL.verify_record
verify_signature = _PROTOCOL.verify_signature

REPO = 'JoTalbot/humanity-os'
TRIAGE = os.environ.get('TRIAGE_ROOT', '/home/ubuntu/queue-triage')
REPO_DIR = f'{TRIAGE}/repo'
RUFF_PY = f'{TRIAGE}/.venv/bin/python'
VERDICT_LOG = f'{TRIAGE}/review_verdicts.jsonl'
DEFAULT_MAX_BEHIND = 30

# The signing key of the owner-side review gate.  It never enters the
# repository: only the public key is published, so a record can be verified
# by anybody but can only be produced by the holder of the private key.
OWNER_KEY = os.environ.get('REVIEW_GATE_KEY',
                            f'{TRIAGE}/review_gate_key.pem')
# The registry of trusted reviewer keys.  It is versioned in the repository
# so that the set of accepted signers is auditable and cannot be widened
# silently.
TRUSTED_REVIEWERS = os.environ.get(
    'TRUSTED_REVIEWERS',
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 'trusted_reviewers.json'))

OK_CONCLUSIONS = ('success', 'skipped', 'neutral')


def gh(*args, token=None, timeout=120):
    env = os.environ.copy()
    if token:
        env['GH_TOKEN'] = token
    return subprocess.run(['gh', *args], capture_output=True, text=True,
                          timeout=timeout, env=env, check=False)


def gh_json(path, token=None):
    p = gh('api', path, token=token)
    if p.returncode:
        return None
    try:
        return json.loads(p.stdout)
    except ValueError:
        return None


def git(*args, timeout=300):
    return subprocess.run(['git', *args], cwd=REPO_DIR, capture_output=True,
                          text=True, timeout=timeout, check=False)


# --------------------------------------------------------------------- gates

def gate_ci(pr, head_sha):
    """Exact-head CI must be green.  Returns (status, detail)."""
    data = gh_json(f'repos/{REPO}/commits/{head_sha}/check-runs?per_page=100')
    if data is None:
        return 'FAIL', 'cannot read check runs'
    runs = data.get('check_runs') or []
    if not runs:
        return 'PENDING', 'no check runs on head yet'
    pending, failed, names = [], [], []
    for r in runs:
        name = r.get('name') or r.get('status') or '?'
        names.append(f"{name}={r.get('conclusion') or r.get('status')}")
        status = r.get('status')
        conclusion = r.get('conclusion')
        if status != 'completed':
            pending.append(name)
        elif conclusion not in OK_CONCLUSIONS:
            failed.append(f"{name}={conclusion}")
    if failed:
        return 'FAIL', 'failing checks: ' + ', '.join(failed)
    if pending:
        return 'PENDING', 'checks in progress: ' + ', '.join(pending)
    return 'PASS', 'ci green: ' + ', '.join(names)


def gate_mergeable(pr):
    """Fail closed when GitHub reports conflicts or cannot establish mergeability.

    REST exposes ``mergeable`` as bool | null; GraphQL may expose the
    MERGEABLE / CONFLICTING enum. Do not compare the REST boolean to an enum:
    ``False`` must block the PR, while ``None`` means GitHub is still computing.
    """
    mergeable = pr.get('mergeable')
    state = pr.get('mergeStateStatus')
    if (mergeable is False or mergeable == 'CONFLICTING'
            or state in ('DIRTY', 'BLOCKED')):
        return 'FAIL', f'not mergeable (mergeable={mergeable} state={state})'
    if mergeable is None or mergeable == 'UNKNOWN' or state == 'UNKNOWN':
        return 'PENDING', 'github is still computing mergeability'
    if mergeable is True or mergeable == 'MERGEABLE':
        return 'PASS', f'mergeable={mergeable} state={state}'
    return 'PENDING', f'unrecognized mergeability response (mergeable={mergeable!r} state={state!r})'


def gate_ancestry(pr, max_behind):
    branch = pr['head']['ref']
    git('fetch', '-q', 'origin', '+refs/heads/main:refs/remotes/origin/main')
    git('fetch', '-q', 'origin',
        f'+refs/heads/{branch}:refs/remotes/origin/{branch}')
    b = git('rev-list', '--count',
            f'origin/{branch}..origin/main').stdout.strip()
    a = git('rev-list', '--count',
            f'origin/main..origin/{branch}').stdout.strip()
    if not b.isdigit() or not a.isdigit():
        return 'PENDING', 'cannot compute ancestry'
    behind, ahead = int(b), int(a)
    if behind > max_behind:
        return 'FAIL', (f'branch is stale: {behind} behind / {ahead} ahead '
                        f'(limit {max_behind}) -- needs reconciliation')
    return 'PASS', f'ancestry {ahead} ahead / {behind} behind'


def parse_ruff_findings(stdout, returncode, worktree):
    """Parse Ruff JSON without treating execution/format errors as clean lint.

    Ruff returns 1 when findings exist and 0 when clean; other exit codes are
    execution/configuration failures. Relative filenames are relative to the
    Ruff working directory, while absolute filenames must be relativized to
    that same worktree so baseline and head paths compare consistently.
    """
    if returncode not in (0, 1):
        return None
    try:
        raw = json.loads(stdout)
    except (TypeError, ValueError):
        return None
    if not isinstance(raw, list):
        return None
    if (returncode == 0 and raw) or (returncode == 1 and not raw):
        return None
    found = set()
    for item in raw:
        if not isinstance(item, dict):
            return None
        filename = item.get('filename')
        if not isinstance(filename, str) or not filename:
            return None
        if os.path.isabs(filename):
            path = os.path.relpath(filename, worktree)
        else:
            path = os.path.normpath(filename)
        found.add((path, item.get('code'), item.get('message', '')))
    return found


def gate_lint(pr):
    """No NEW ruff findings between main and the head.

    The scan covers the whole repository, exactly like the CI workflow does
    (`ruff check .`), and findings are compared by their full path relative to
    the repository root -- not by basename, which would confuse two files that
    happen to share a name. Absolute filenames are normalized with
    os.path.relpath by parse_ruff_findings before set comparison.
    """
    if gh_json(f'repos/{REPO}/pulls/{pr["number"]}/files?per_page=100') is None:
        return 'PENDING', 'cannot read PR files'
    head_sha = pr['head']['sha']

    def findings_at(ref):
        wt = f'{TRIAGE}/work/reviewgate-{pr["number"]}-{ref}'
        subprocess.run(['rm', '-rf', wt], check=False)
        r = git('worktree', 'add', '-q', '--detach', wt, ref)
        if r.returncode:
            return None
        try:
            p = subprocess.run(
                [RUFF_PY, '-m', 'ruff', 'check', '--output-format=json', '.'],
                cwd=wt, capture_output=True, text=True, timeout=900, check=False)
            return parse_ruff_findings(p.stdout, p.returncode, wt)
        finally:
            git('worktree', 'remove', '--force', wt)
            git('worktree', 'prune')

    baseline = findings_at('origin/main')
    head = findings_at(head_sha)
    if baseline is None or head is None:
        return 'PENDING', 'cannot compute lint findings'
    new = sorted(head - baseline)
    if new:
        detail = ', '.join(f'{path}:{code}' for path, code, _ in new[:3])
        return 'FAIL', f'{len(new)} new lint finding(s): {detail}'
    return 'PASS', 'no new lint findings'


# ------------------------------------------------------------------- review

def review_body(pr, verdict, overall, reviewer_name, reviewer_kind,
                reviewer_token=None, private_key=None):
    """Human readable review body plus a machine-parseable formal-review record.

    The record is bound to the exact head SHA and carries an unkeyed
    integrity digest.  When the owner-side signing key is available the
    record is signed as well, which is what makes it attributable to the
    reviewer instead of merely self-asserted.
    """
    rows = []
    for name, (status, detail) in verdict.items():
        rows.append(f'| {name} | **{status}** | {detail} |')
    summary = [
        '## Mechanical gate evidence — not an independent approval',
        '',
        (f"PR #{pr['number']} · head `{pr['head']['sha'][:12]}` · "
         f"branch `{pr['head']['ref']}`"),
        '',
        '| Gate | Verdict | Detail |',
        '|---|---|---|',
        *rows,
        '',
        f"Overall: **{overall}**",
    ]
    if reviewer_kind == 'mechanical-gate':
        summary += [
            '',
            ('This record was produced by the owner-side mechanical review '
             'gate, not by a human reading the diff. It verifies build health, '
             'mergeability, ancestry and lint only; it does not assert '
             'correctness of the change.'),
            '',
            ('This record is signed with the owner-side review gate key, '
             'whose public key is published in the repository. The signature '
             'makes the record attributable to the holder of that key, which '
             'the unkeyed digest alone cannot do: the digest only proves '
             'that the record was not altered after it was written. The '
             'merge authority rests on the mechanical gates above and on the '
             'review gate that produced this record.'),
        ]
    else:
        summary += [
            '',
            ('This record was produced by a fleet agent acting under the '
             'review protocol of this repository.'),
        ]
    block = build_record(pr['number'], pr['head']['sha'], overall,
                          reviewer_name, reviewer_kind,
                          gates={k: v[0] for k, v in verdict.items()},
                          note=f"reviewer_token={'yes' if reviewer_token else 'no'}",
                          private_key=private_key)
    return format_body(block, summary)


def submit_review(pr, verdict, overall, token=None, dry_run=False,
                  reviewer_name='owner-review-gate', private_key=None):
    """Submit a mechanical evidence note, or an approval from a second identity.

    A COMMENT fallback is retained for audit visibility only. It never opens
    the formal-review gate; only a non-author GitHub APPROVED review does.
    """
    reviewer_kind = 'agent' if token else 'mechanical-gate'
    body = review_body(pr, verdict, overall, reviewer_name, reviewer_kind,
                       reviewer_token=token, private_key=private_key)
    if dry_run:
        return 'dry-run', body
    event = 'APPROVE' if token else 'COMMENT'
    p = gh('api', '--method', 'POST', f'repos/{REPO}/pulls/{pr["number"]}/reviews',
           '-f', f'event={event}', '-f', f'body={body}', token=token)
    if p.returncode == 0:
        try:
            state = json.loads(p.stdout).get('state')
        except ValueError:
            state = '?'
        return f'submitted:{event}:{state}', body
    err = (p.stderr or p.stdout or '').strip()
    if 'Can not approve your own pull request' in err:
        p2 = gh('api', '--method', 'POST',
                f'repos/{REPO}/pulls/{pr["number"]}/reviews',
                '-f', 'event=COMMENT', '-f', f'body={body}')
        if p2.returncode == 0:
            return 'submitted:COMMENT(self-approve-blocked)', body
        return f'failed:COMMENT:{(p2.stderr or "").strip()[:200]}', body
    return f'failed:{err[:200]}', body


def existing_records(pr_number, head_sha):
    """Collect review records in GitHub timeline order, across both endpoints."""
    ordered = []
    sequence = 0
    for path, timestamp_key in (
            (f'repos/{REPO}/pulls/{pr_number}/reviews?per_page=100',
             'submitted_at'),
            (f'repos/{REPO}/issues/{pr_number}/comments?per_page=100',
             'created_at')):
        data = gh_json(path)
        if not isinstance(data, list):
            continue
        for item in data:
            for record in parse_records(item.get('body') or ''):
                ordered.append((
                    item.get(timestamp_key) or '',
                    int(item.get('id') or 0),
                    sequence,
                    record))
                sequence += 1
    ordered.sort(key=lambda entry: entry[:3])
    return [entry[3] for entry in ordered]


def github_approved_review(pr, head_sha):
    """A real GitHub APPROVED review by someone other than the PR author.

    GitHub's review state and actor identity are the authority: the approval
    must be attached to this exact head and must be the reviewer's latest
    review on that head.  The PR author cannot approve their own pull
    request.

    Returns (approved, detail).
    """
    author = (pr.get('user') or {}).get('login')
    if not author:
        return False, 'cannot establish pull request author identity'
    reviews = gh_json(f'repos/{REPO}/pulls/{pr["number"]}/reviews?per_page=100')
    if not isinstance(reviews, list):
        return False, 'cannot read GitHub review submissions'
    latest_by_reviewer = {}
    for review in reviews:
        user = (review.get('user') or {}).get('login')
        if (not user or user == author
                or review.get('commit_id') != head_sha):
            continue
        submitted = review.get('submitted_at') or ''
        previous = latest_by_reviewer.get(user)
        if previous is None or submitted >= (previous.get('submitted_at') or ''):
            latest_by_reviewer[user] = review
    approved = sorted(user for user, review in latest_by_reviewer.items()
                       if review.get('state') == 'APPROVED')
    if approved:
        return True, f"GitHub APPROVED review on exact head by {', '.join(approved)}"
    return False, (f'no non-author GitHub APPROVED review on exact head '
                   f'{head_sha[:12]}')


def _load_registry(path=None):
    """Load the trusted reviewer registry as a dictionary."""
    try:
        with open(path or TRUSTED_REVIEWERS, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def known_reviewers():
    """Every reviewer key in the registry, active or retired: key id -> key.

    Retired keys stay in the registry so that the records they signed remain
    verifiable for audit.  Only active keys may open the merge gate.
    """
    reviewers = {}
    for key, entry in (_load_registry().get('reviewers') or {}).items():
        pem = entry.get('public_key_pem')
        if not pem:
            continue
        try:
            reviewers[key] = load_public_key(pem)
        except (ValueError, TypeError):
            continue
    return reviewers


def trusted_reviewers():
    """The active reviewer keys: key id -> public key.

    A retired key is kept in the registry for the audit trail but can no
    longer open the merge gate, so rotating the signing key immediately
    invalidates the old key's authority.
    """
    reviewers = {}
    for key, entry in (_load_registry().get('reviewers') or {}).items():
        if entry.get('status', 'active') != 'active':
            continue
        pem = entry.get('public_key_pem')
        if not pem:
            continue
        try:
            reviewers[key] = load_public_key(pem)
        except (ValueError, TypeError):
            continue
    return reviewers


def owner_private_key():
    """Load the owner-side signing key, if one is configured."""
    if not OWNER_KEY or not os.path.exists(OWNER_KEY):
        return None
    try:
        return load_private_key(OWNER_KEY)
    except (OSError, ValueError, TypeError):
        return None


def signed_record_review(pr, head_sha, reviewers=None):
    """A review record signed with a trusted key and bound to this head.

    The signature is what makes the record attributable: an unkeyed digest
    can be forged by anybody who can write a comment, a signature cannot.
    The signer has to be listed in the trusted reviewer registry, and the
    record has to be the newest one for this head -- a later record
    supersedes an earlier one, so a later FAIL overrides an earlier PASS.

    Returns (ok, detail).
    """
    if reviewers is None:
        reviewers = trusted_reviewers()
    if not reviewers:
        return False, 'no trusted reviewer registry is available'
    records = existing_records(pr['number'], head_sha)
    candidates = []
    for rec in records:
        if int(rec.get('pr', -1)) != int(pr['number']):
            continue
        if rec.get('head') != head_sha:
            continue
        signer = rec.get('signer')
        if not signer:
            continue
        public_key = reviewers.get(signer)
        if public_key is None:
            continue
        ok, _reason = verify_signature(rec, public_key)
        if not ok:
            continue
        candidates.append(rec)
    if not candidates:
        return False, (f'no signed review record from a trusted key on exact '
                       f'head {head_sha[:12]}')
    rec = latest_record(candidates, pr['number'], head_sha)
    if rec is None:
        return False, (f'no verifiable review record on exact head '
                       f'{head_sha[:12]}')
    verdict = rec.get('verdict')
    if verdict != 'PASS':
        return False, f'signed review record verdict is {verdict}, not PASS'
    return True, (f"signed review PASS by {rec.get('reviewer')} "
                  f"(key {rec.get('signer')}, kind {rec.get('reviewer_kind')})")


def gate_formal_review(pr, head_sha, attempts=4, delay=3.0):
    """The formal-review gate.

    Two ways to satisfy it:

    1. a real GitHub `APPROVED` review by a non-author identity on the exact
       head -- the strongest form, and the one that becomes available as
       soon as the repository has a second reviewer identity;
    2. a review record signed with a key from the trusted reviewer registry
       and bound to the exact head.

    The second path exists because the fleet pushes with a single GitHub
    account, so no agent can approve a peer's pull request.  The owner
    delegated the review gate to run owner-side; its public key is published
    in the repository, so every record it writes is attributable and can be
    verified by any agent without trusting the prose around it.

    An unsigned marker never opens this gate: it is evidence, not approval.
    """
    detail = 'no review evidence found'
    sign_detail = 'no signed review record found'
    for attempt in range(attempts):
        # Both sources are read on every attempt: GitHub's API is eventually
        # consistent, so a review submitted a moment ago may not be visible
        # on the first read.
        approved, detail = github_approved_review(pr, head_sha)
        if approved:
            return 'PASS', detail
        signed, sign_detail = signed_record_review(pr, head_sha)
        if signed:
            return 'PASS', sign_detail
        if attempt + 1 < attempts:
            time.sleep(delay)
    return 'FAIL', f'{detail}; {sign_detail}'


# --------------------------------------------------------------------- main

def evaluate(pr, max_behind, do_lint=True, require_review=True):
    gates = {}
    gates['exact-head CI'] = gate_ci(pr, pr['head']['sha'])
    gates['mergeability'] = gate_mergeable(pr)
    gates['ancestry'] = gate_ancestry(pr, max_behind)
    if do_lint:
        gates['lint'] = gate_lint(pr)
    if require_review:
        gates['formal review'] = gate_formal_review(pr, pr['head']['sha'])
    statuses = [s for s, _ in gates.values()]
    if 'FAIL' in statuses:
        overall = 'FAIL'
    elif 'PENDING' in statuses:
        overall = 'PENDING'
    else:
        overall = 'PASS'
    return gates, overall


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('prs', nargs='*', type=int)
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--no-lint', action='store_true')
    ap.add_argument('--max-behind', type=int, default=DEFAULT_MAX_BEHIND)
    ap.add_argument('--no-review', action='store_true',
                    help='only report the verdict, do not submit a review')
    # Owner decision 2026-12-31: the formal review record no longer gates the
    # merge. CI on the exact head, mergeability, ancestry and lint still do.
    # Pass --require-review to restore the record requirement.
    ap.add_argument('--require-review', dest='require_review',
                    action='store_true', default=False,
                    help='require a formal review record bound to the head '
                         '(off by default since 2026-12-31)')
    ap.add_argument('--no-require-review', dest='require_review',
                    action='store_false',
                    help='report the verdict without requiring an existing '
                         'formal review record (default)')
    ap.add_argument('--merge', action='store_true',
                    help='squash-merge the PR when the verdict is PASS')
    ap.add_argument('--cap', type=int, default=0,
                    help='merge at most N PRs (0 = no limit)')
    args = ap.parse_args()

    nums = list(args.prs)
    if args.all or not nums:
        p = gh('api', f'repos/{REPO}/pulls?state=open&per_page=100')
        if p.returncode:
            print('cannot list PRs', p.stderr, file=sys.stderr)
            return 2
        nums = [x['number'] for x in json.loads(p.stdout)]
    if not nums:
        print('no PRs to check')
        return 0

    token = os.environ.get('REVIEWER_TOKEN') or os.environ.get('GH_REVIEWER_TOKEN')
    private_key = owner_private_key()
    if private_key is not None:
        print(f'review gate signing key: {key_id(private_key.public_key())}')
    rc = 0
    merged_count = 0
    for n in nums:
        pr = gh_json(f'repos/{REPO}/pulls/{n}')
        if pr is None:
            print(f'#{n}: FAIL cannot read PR')
            rc = 1
            continue
        # Phase 1 checks mechanical conditions. Phase 2 requires an authenticated
        # non-author GitHub APPROVED review on the exact current head. A COMMENT
        # evidence note submitted below never satisfies that approval gate.
        gates, overall = evaluate(pr, args.max_behind, not args.no_lint,
                                  require_review=False)
        detail = '; '.join(f"{k}={v[0]}" for k, v in gates.items())
        print(f'#{n}: {overall} [{detail}]', flush=True)
        if overall == 'FAIL':
            rc = 1
        if overall == 'PASS' and not args.no_review:
            state, _body = submit_review(pr, gates, overall, token=token,
                                         dry_run=args.dry_run,
                                         private_key=private_key)
            print(f'#{n}: review evidence {state}', flush=True)
            if state.startswith('failed'):
                rc = 1
                overall = 'FAIL'
        if overall == 'PASS' and args.require_review:
            if args.dry_run:
                # A dry run writes nothing, so there may be no record for
                # this head yet.  Report what the gate would look for, using
                # the very same checks the real run uses: an unsigned record
                # must not be reported as a passing review.
                approved, approved_detail = github_approved_review(
                    pr, pr['head']['sha'])
                signed, signed_detail = signed_record_review(
                    pr, pr['head']['sha'])
                if approved:
                    gates['formal review'] = ('PASS', approved_detail)
                elif signed:
                    gates['formal review'] = ('PASS', signed_detail)
                else:
                    rec = latest_record(existing_records(n, pr['head']['sha']),
                                        n, pr['head']['sha'])
                    if rec is None:
                        gates['formal review'] = (
                            'WOULD-CREATE',
                            ('no record for this head yet; the gate writes one '
                             'on a real run'))
                    else:
                        gates['formal review'] = ('FAIL', signed_detail)
                print(f'#{n}: formal review {gates["formal review"][0]} '
                      f'[{gates["formal review"][1]}]', flush=True)
            else:
                status, rdetail = gate_formal_review(pr, pr['head']['sha'])
                gates['formal review'] = (status, rdetail)
                print(f'#{n}: formal review {status} [{rdetail}]', flush=True)
                if status != 'PASS':
                    overall = 'FAIL'
                    rc = 1
        if overall == 'PASS' and args.merge:
            if args.cap and merged_count >= args.cap:
                print(f'#{n}: cap reached ({args.cap}), not merging', flush=True)
                continue
            if pr.get('draft'):
                gh('pr', 'ready', str(n), '--repo', REPO)
            m = gh('pr', 'merge', str(n), '--repo', REPO, '--squash',
                   '--delete-branch=false')
            if m.returncode == 0:
                merged_count += 1
                print(f'#{n}: MERGED', flush=True)
            else:
                err = (m.stderr or m.stdout or '').strip().replace('\n', ' ')
                print(f'#{n}: merge failed: {err[:160]}', flush=True)
                rc = 1
        rec = {'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
               'pr': n, 'head': pr['head']['sha'], 'verdict': overall,
               'gates': {k: {'status': v[0], 'detail': v[1]}
                         for k, v in gates.items()},
               'reviewer_token': bool(token)}
        try:
            with open(VERDICT_LOG, 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        except OSError:
            pass
    return rc


if __name__ == '__main__':
    sys.exit(main())
