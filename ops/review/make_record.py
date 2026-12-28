"""Build a formal review record for a pull request.

The fleet runs on a single GitHub account, so an ``APPROVE`` review can never
be produced (GitHub refuses to approve your own pull request).  A formal
review is therefore a signed *record* bound to the exact head SHA, delivered
as a review submission or a pull request comment -- see
``docs/REVIEW_PROTOCOL.md``.

This helper prints that record ready to paste.  It is the agent-facing entry
point of the protocol::

    python ops/review/make_record.py --pr 2792 --head <sha> --verdict PASS \\
        --reviewer agent-4 --gates ci=PASS,lint=PASS

The printed text contains a machine-parseable marker block, so any other
agent (or the review gate) can verify that the record is bound to this exact
pull request and this exact commit.
"""
from __future__ import annotations

import argparse
import sys

try:
    from ops.review.review_protocol import build_record
except ModuleNotFoundError:  # pragma: no cover - direct execution of this file
    import os

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from review_protocol import build_record


def _gates(value):
    gates = {}
    for item in (value or '').split(','):
        item = item.strip()
        if not item:
            continue
        name, _, status = item.partition('=')
        if not status:
            raise SystemExit(f'bad --gates entry {item!r}: expected NAME=STATUS')
        gates[name.strip()] = status.strip()
    return gates


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pr', type=int, required=True,
                    help='pull request number the record is bound to')
    ap.add_argument('--head', required=True,
                    help='exact head SHA the record is bound to')
    ap.add_argument('--verdict', required=True, choices=('PASS', 'FAIL'))
    ap.add_argument('--reviewer', required=True,
                    help='who performs the review (agent id, gate name, owner)')
    ap.add_argument('--kind', default='agent',
                    choices=('agent', 'mechanical-gate', 'owner'),
                    help='what kind of review this is; it states honestly what '
                         'the record asserts')
    ap.add_argument('--gates', default='',
                    help='comma separated NAME=STATUS pairs that were checked')
    ap.add_argument('--note', default='', help='optional free text')
    ap.add_argument('--body', action='store_true',
                    help='print the record together with a short human readable '
                         'summary')
    args = ap.parse_args(argv)

    gates = _gates(args.gates)
    block = build_record(args.pr, args.head, args.verdict, args.reviewer,
                         args.kind, gates=gates, note=args.note)
    if args.body:
        summary = [
            f'## Formal review record — PR #{args.pr}',
            '',
            (f"head `{args.head[:12]}` · verdict **{args.verdict}** · "
             f'reviewer `{args.reviewer}` ({args.kind})'),
        ]
        if gates:
            summary += ['', '| Gate | Verdict |', '|---|---|']
            summary += [f'| {name} | {status} |'
                        for name, status in sorted(gates.items())]
        print('\n'.join(summary + ['', block]))
    else:
        print(block)
    return 0


if __name__ == '__main__':
    sys.exit(main())
