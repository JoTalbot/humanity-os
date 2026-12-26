"""Regression tests for bounded GitHub Actions CI job runtimes."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
RELEASE_WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"


def _job_timeout(workflow: str, job_name: str) -> int:
    """Read a job-level timeout without accepting a workflow-level or sibling value."""
    lines = workflow.splitlines()
    header = f"  {job_name}:"
    in_job = False

    for line in lines:
        if line == header:
            in_job = True
            continue
        if in_job and line.startswith("  ") and not line.startswith("    ") and line.endswith(":"):
            break
        if in_job and line.startswith("    timeout-minutes:"):
            value = line.partition(":")[2].strip()
            assert value.isdecimal(), f"CI {job_name!r} timeout must be an integer"
            return int(value)

    raise AssertionError(f"CI workflow is missing a finite timeout for {job_name!r}")


def test_ci_quality_job_has_a_finite_runtime_bound() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    timeout = _job_timeout(workflow, "quality")
    assert 1 <= timeout <= 30


def test_ci_timeout_guard_rejects_missing_and_non_integer_values() -> None:
    for workflow in (
        "jobs:\n  quality:\n    runs-on: ubuntu-latest",
        "jobs:\n  quality:\n    timeout-minutes: unlimited",
    ):
        try:
            _job_timeout(workflow, "quality")
        except AssertionError:
            continue
        raise AssertionError("CI timeout guard accepted an absent or invalid timeout")


def test_ci_timeout_guard_does_not_borrow_a_sibling_job_timeout() -> None:
    workflow = (
        "jobs:\n"
        "  quality:\n"
        "    runs-on: ubuntu-latest\n"
        "  package:\n"
        "    timeout-minutes: 10\n"
    )
    try:
        _job_timeout(workflow, "quality")
    except AssertionError:
        return
    raise AssertionError("CI quality job borrowed a sibling job timeout")


def test_release_jobs_have_finite_runtime_bounds() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    validate_timeout = _job_timeout(workflow, "validate")
    publish_timeout = _job_timeout(workflow, "publish")
    assert 1 <= validate_timeout <= 60
    assert 1 <= publish_timeout <= 15


def test_release_timeout_guard_rejects_missing_and_non_integer_values() -> None:
    for workflow in (
        "jobs:\\n  validate:\\n    runs-on: ubuntu-latest",
        "jobs:\\n  publish:\\n    timeout-minutes: unlimited",
    ):
        try:
            _job_timeout(workflow, "validate" if "validate:" in workflow else "publish")
        except AssertionError:
            continue
        raise AssertionError("Release timeout guard accepted an absent or invalid timeout")


def test_release_timeout_guard_does_not_borrow_a_sibling_job_timeout() -> None:
    workflow = (
        "jobs:\\n"
        "  validate:\\n"
        "    runs-on: ubuntu-latest\\n"
        "  publish:\\n"
        "    timeout-minutes: 10\\n"
    )
    try:
        _job_timeout(workflow, "validate")
    except AssertionError:
        return
    raise AssertionError("Release validate job borrowed a sibling publish timeout")
