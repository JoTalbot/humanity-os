"""Fail closed when a release version is not newer than every published tag."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

_VERSION = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


def parse_version(value: str) -> tuple[int, int, int]:
    match = _VERSION.fullmatch(value.removeprefix("v"))
    if match is None:
        raise ValueError(f"unsupported release version: {value!r}; expected MAJOR.MINOR.PATCH")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def validate_release_version(
    project_version: str,
    release_tag: str,
    existing_tags: list[str],
) -> None:
    """Require an exact project/tag match and a strictly increasing stable version."""
    candidate = parse_version(project_version)
    if release_tag != f"v{project_version}":
        raise ValueError(
            f"release tag {release_tag!r} does not match project version {project_version!r}"
        )

    previous = [
        parse_version(tag)
        for tag in existing_tags
        if tag != release_tag and _VERSION.fullmatch(tag.removeprefix("v"))
    ]
    if previous and candidate <= max(previous):
        latest = ".".join(str(part) for part in max(previous))
        raise ValueError(
            f"release version {project_version} must be newer than "
            f"the latest existing tag v{latest}"
        )


def main() -> int:
    release_tag = sys.argv[1] if len(sys.argv) == 2 else ""
    if not release_tag:
        raise SystemExit("usage: validate_version.py vMAJOR.MINOR.PATCH")

    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    tags = subprocess.run(
        ["git", "tag", "--list", "v[0-9]*"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    try:
        validate_release_version(project["version"], release_tag, tags)
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"Release blocked: {error}") from error

    print(f"Release version {release_tag} is newer than all prior version tags.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
