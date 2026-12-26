"""Fail-closed regression guards for Dependabot update coverage."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".github" / "dependabot.yml"


def _update_blocks() -> dict[str, str]:
    text = CONFIG.read_text(encoding="utf-8")
    matches = list(re.finditer(r"(?m)^  - package-ecosystem: ([^\\n]+)\\n", text))
    blocks: dict[str, str] = {}

    for index, match in enumerate(matches):
        ecosystem = match.group(1).strip()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        assert ecosystem not in blocks, f"duplicate Dependabot ecosystem: {ecosystem}"
        blocks[ecosystem] = text[match.start():end]

    return blocks


def test_dependabot_covers_all_project_dependency_ecosystems() -> None:
    blocks = _update_blocks()

    assert set(blocks) == {"pip", "npm", "github-actions"}


def test_dependabot_updates_every_ecosystem_weekly_from_repository_root() -> None:
    for ecosystem, block in _update_blocks().items():
        assert re.search(r"(?m)^    directory: /$", block), ecosystem
        assert re.search(r"(?ms)^    schedule:\\n      interval: weekly$", block), ecosystem


def test_dependabot_keeps_update_pull_requests_bounded() -> None:
    for ecosystem, block in _update_blocks().items():
        match = re.search(r"(?m)^    open-pull-requests-limit: (\\d+)$", block)
        assert match is not None, f"{ecosystem} must have an explicit PR limit"
        assert 1 <= int(match.group(1)) <= 10, ecosystem
