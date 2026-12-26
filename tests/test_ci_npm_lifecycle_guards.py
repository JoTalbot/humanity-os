"""Regression guards for browser-audit npm installation in CI and Release."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    ROOT / ".github" / "workflows" / "ci.yml",
    ROOT / ".github" / "workflows" / "release.yml",
)


def _npm_ci_commands(workflow_text: str) -> list[str]:
    """Return each npm ci invocation, including inline YAML and chained commands."""
    return re.findall(r"(?<![\\w./-])npm\\s+ci\\b([^;&|\\n]*)", workflow_text)


def test_npm_ci_guard_checks_each_chained_invocation() -> None:
    """A safe first command must not mask a later unsafe npm ci invocation."""
    commands = _npm_ci_commands("run: npm ci --ignore-scripts && npm ci")
    assert commands == [" --ignore-scripts ", ""]


def test_npm_ci_guard_finds_inline_yaml_run_commands() -> None:
    """Inline YAML run commands are subject to the same lifecycle-script guard."""
    assert _npm_ci_commands("      - run: npm ci") == [""]


def test_browser_audit_npm_install_disables_lifecycle_scripts() -> None:
    """Keep dependency installation fail-closed against npm lifecycle hooks."""
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        commands = _npm_ci_commands(text)

        assert commands, f"{workflow.name} must install the locked npm graph with npm ci"
        assert all("--ignore-scripts" in command for command in commands), (
            f"{workflow.name} must disable npm lifecycle scripts for every npm ci invocation"
        )
        assert "npm audit --audit-level=high" in text, (
            f"{workflow.name} must retain the high-severity dependency audit"
        )
        assert "npx playwright install --with-deps chromium" in text, (
            f"{workflow.name} must explicitly install Chromium for the browser audit"
        )
