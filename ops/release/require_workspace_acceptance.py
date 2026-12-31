""""Fail-closed release gate for collaborative workspace 0.3."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence


_ISSUE_LOOKUP_TIMEOUT_SECONDS = 30


def require_workspace_acceptance(
    release_tag: str,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> None:
    """Require Issue #3096 to be completed before publishing a 0.3 release."""
    if not release_tag.startswith("v0.3."):
        return

    repository = os.environ.get("GITHUB_REPOSITORY", "")
    repository_parts = repository.split("/")
    if (
        len(repository_parts) != 2
        or any(
            part in {".", ".."} or re.fullmatch(r"[A-Za-z0-9_.-]+", part) is None
            for part in repository_parts
        )
    ):
        raise SystemExit(
            "Release blocked: GITHUB_REPOSITORY is missing or invalid; "
            "cannot verify Issue #3096."
        )

    try:
        response = run(
            [
                "gh",
                "api",
                f"repos/{repository}/issues/3096",
                "--jq",
                "[.state, .state_reason] | @tsv",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=_ISSUE_LOOKUP_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise SystemExit(
            "Release blocked: unable to verify Issue #3096 acceptance."
        ) from error

    lines = response.stdout.splitlines()
    if len(lines) != 1 or lines[0].split("\\t") != ["closed", "completed"]:
        observed = response.stdout.strip() or "<empty response>"
        raise SystemExit(
            "Release blocked: 0.3 requires Issue #3096 to be closed as "
            f"completed (received {observed!r})."
        )


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 1 or not arguments[0]:
        raise SystemExit("Usage: require_workspace_acceptance.py RELEASE_TAG")
    require_workspace_acceptance(arguments[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
