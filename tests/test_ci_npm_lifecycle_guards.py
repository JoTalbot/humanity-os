"""Regression guards for browser-audit npm installation in CI and Release."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    ROOT / ".github" / "workflows" / "ci.yml",
    ROOT / ".github" / "workflows" / "release.yml",
)


def test_browser_audit_npm_install_disables_lifecycle_scripts() -> None:
    """Keep dependency installation fail-closed against npm lifecycle hooks."""
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        commands = re.findall(r"(?m)^\\s*npm\\s+ci(?:\\s+[^\\n]*)?$", text)

        assert commands, f"{workflow.name} must install the locked npm graph with npm ci"
        assert all("--ignore-scripts" in command for command in commands), (
            f"{workflow.name} must disable npm lifecycle scripts for every npm ci invocation"
        )
        assert "npm audit --audit-level=high" in text, (
            f"{workflow.name} must retain the high-severity dependency audit"
        )
        assert "npx playwright install --with-deps chromium" in text, (
            f"{workflow.name} must install the browser explicitly after lifecycle hooks are disabled"
        )
