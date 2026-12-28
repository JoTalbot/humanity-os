#!/usr/bin/env python3
"""Fail a pull request that adds research artifacts without a recorded decision.

`docs/research/RESEARCH_DISPOSITION_2026-12-28.md` requires every research
probe to carry an explicit `implement` or `close` decision, so that the
research backlog stops accumulating probes that change nothing. This gate
enforces that requirement for newly added research artifacts.

The rules are:

* a newly added note under `docs/research/` (or `research/`) must state the
  decision, on a line of the form ``Decision: implement`` or
  ``Decision: close``;
* a newly added probe -- a file under `research_prototypes/`, or a
  ``benchmarks/probe_*`` file -- must be accompanied by such a note.

Only added files are inspected, so editing an existing note that predates the
rule does not fail on its own. The gate fails closed: if the changed files
cannot be determined, the requirement cannot be verified and the run fails.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

NOTE_DIRECTORIES = ("docs/research/", "research/")
PROBE_DIRECTORIES = ("research_prototypes/",)
PROBE_PREFIXES = ("benchmarks/probe_",)

DECISION = re.compile(
    r"\bdecision\b\s*[:\-—]\s*(implement|close)\b",
    re.IGNORECASE,
)


def is_note(path: str) -> bool:
    """Is this path a research note that carries the decision?"""
    return path.startswith(NOTE_DIRECTORIES)


def is_probe(path: str) -> bool:
    """Is this path a research probe that needs an accompanying note?"""
    return path.startswith(PROBE_DIRECTORIES) or path.startswith(PROBE_PREFIXES)


def recorded_decision(text: str) -> str | None:
    """Return the decision a note records, or None when it records none.

    Markdown emphasis is removed before the line is read, so
    ``**Decision:** implement`` and ``- Decision: close`` are both accepted.
    """
    for line in text.splitlines():
        normalised = line.replace("*", "").replace("_", "").replace("`", "").strip()
        match = DECISION.search(normalised)
        if match:
            return match.group(1).lower()
    return None


def problems(added: list[str], read_text) -> list[str]:
    """Return the reasons the added files fail the requirement."""
    notes = [path for path in added if is_note(path)]
    probes = [path for path in added if is_probe(path)]
    found: list[str] = []

    if probes and not notes:
        found.append(
            "a research probe was added without a note that records the "
            "decision: " + ", ".join(sorted(probes))
        )

    for note in notes:
        decision = recorded_decision(read_text(note))
        if decision is None:
            found.append(
                f"{note} does not record a decision. Add a line to the note, "
                "for example:\n\n    Decision: close\n\nor\n\n    "
                "Decision: implement\n"
            )
    return found


def added_files(base: str, head: str, repository: Path | None = None) -> list[str]:
    """List the files that the head adds relative to the base."""
    completed = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=A", base, head],
        check=True,
        capture_output=True,
        text=True,
        cwd=str(repository) if repository is not None else None,
    )
    return [line for line in completed.stdout.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD~1", help="the base commit-ish")
    parser.add_argument("--head", default="HEAD", help="the head commit-ish")
    parser.add_argument(
        "--root", default=".", help="the repository root that holds the notes"
    )
    arguments = parser.parse_args(argv)

    root = Path(arguments.root).resolve()
    try:
        added = added_files(arguments.base, arguments.head, root)
    except subprocess.CalledProcessError as error:
        print(
            "Research decision gate: could not determine the changed files "
            f"({error.stderr.strip() or error}); the requirement cannot be "
            "verified.",
            file=sys.stderr,
        )
        return 1

    def read_text(path: str) -> str:
        return (root / path).read_text(encoding="utf-8")

    found = problems(added, read_text)
    if found:
        print(
            "Research decision gate: this pull request adds research "
            "artifacts without a recorded decision.",
            file=sys.stderr,
        )
        for reason in found:
            print(f"  - {reason}", file=sys.stderr)
        return 1

    if added:
        print(
            "Research decision gate: no added research artifact without a "
            f"recorded decision ({len(added)} added file(s) inspected)."
        )
    else:
        print("Research decision gate: no added files; nothing to decide.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
