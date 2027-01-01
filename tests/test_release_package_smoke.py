"""Regression coverage for the clean-distribution smoke test."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).parents[1]
SMOKE_SCRIPT = ROOT / "scripts" / "release_package_smoke.py"


def test_release_package_smoke_script_runs_against_installed_application() -> None:
    result = subprocess.run(
        [sys.executable, str(SMOKE_SCRIPT)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert "non-member /v1 fail-closed boundary" in result.stdout


def test_ci_and_release_run_the_same_packaged_api_smoke_for_wheel_and_sdist() -> None:
    for workflow_path in (
        ROOT / ".github" / "workflows" / "ci.yml",
        ROOT / ".github" / "workflows" / "release.yml",
    ):
        workflow = workflow_path.read_text(encoding="utf-8")
        assert workflow.count("scripts/release_package_smoke.py") == 2, (
            f"{workflow_path.name} must smoke-test both wheel and sdist with the "
            "shared fail-closed package check"
        )
