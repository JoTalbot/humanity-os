#!/usr/bin/env python3
"""Audit installed third-party distributions without querying PyPI for this local project."""

from __future__ import annotations

import re
import subprocess
import tempfile
from importlib.metadata import distributions
from pathlib import Path

PROJECT_DISTRIBUTION = "humanity-os"


def _canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def main() -> None:
    requirements_by_name: dict[str, str] = {}
    for distribution in distributions():
        name = distribution.metadata.get("Name")
        if not name:
            continue
        canonical_name = _canonical_name(name)
        if canonical_name == _canonical_name(PROJECT_DISTRIBUTION):
            continue
        requirements_by_name[canonical_name] = f"{name}=={distribution.version}"

    requirements = sorted(requirements_by_name.values())
    if not requirements:
        raise SystemExit("No installed third-party distributions were found to audit.")

    with tempfile.TemporaryDirectory(prefix="humanity-os-dependency-audit-") as directory:
        requirement_file = Path(directory) / "requirements-audit.txt"
        requirement_file.write_text("\n".join(requirements) + "\n", encoding="utf-8")
        print(
            f"Auditing {len(requirements)} installed third-party distributions; "
            f"excluding only the local {PROJECT_DISTRIBUTION} project package."
        )
        subprocess.run(
            ["pip-audit", "--no-deps", "--requirement", str(requirement_file)],
            check=True,
        )


if __name__ == "__main__":
    main()
