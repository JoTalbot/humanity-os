""""Regression tests for bounded GitHub Actions CI job runtimes."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _job_timeout(workflow: str, job_name: str) -> int:
    """Read one unambiguous job-level timeout, rejecting duplicate YAML keys."""
    lines = workflow.splitlines()
    header = f"  {job_name}:"
    in_job = False
    values: list[str] = []

    for line in lines:
        if line == header:
            in_job = True
            continue
        if in_job and line.startswith("  ") and not line.startswith("    ") and line.endswith(":"):
            break
        if in_job and line.startswith("    timeout-minutes:"):
            value = line.partition(":")[2].strip()
            assert value.isdecimal(), f"CI {job_name!r} timeout must be an integer"
            values.append(value)

    assert len(values) == 1, (
        f"CI {job_name!r} must define exactly one job-level timeout; found {len(values)}"
    )
    return int(values[0])


def test_ci_quality_job_has_a_finite_runtime_bound() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    timeout = _job_timeout(workflow, "quality")
    assert 1 <= timeout <= 30


def test_ci_timeout_guard_rejects_missing_and_non_integer_values() -> None:
    for workflow in (
        "jobs:\\n  quality:\\n    runs-on: ubuntu-latest",
        "jobs:\\n  quality:\\n    timeout-minutes: unlimited",
    ):
        try:
            _job_timeout(workflow, "quality")
        except AssertionError:
            continue
        raise AssertionError("CI timeout guard accepted an absent or invalid timeout")


def test_ci_timeout_guard_rejects_duplicate_job_level_values() -> None:
    workflow = (
        "jobs:\\n"
        "  quality:\\n"
        "    timeout-minutes: 20\\n"
        "    timeout-minutes: 40\\n"
    )
    try:
        _job_timeout(workflow, "quality")
    except AssertionError:
        return
    raise AssertionError("CI timeout guard accepted duplicate job-level timeout keys")


def test_ci_timeout_guard_does_not_borrow_a_sibling_job_timeout() -> None:
    workflow = (
        "jobs:\\n"
        "  quality:\\n"
        "    runs-on: ubuntu-latest\\n"
        "  package:\\n"
        "    timeout-minutes: 10\\n"
    )
    try:
        _job_timeout(workflow, "quality")
    except AssertionError:
        return
    raise AssertionError("CI quality job borrowed a sibling job timeout")


def test_release_jobs_have_finite_runtime_bounds() -> None:
    release_workflow = ROOT / ".github" / "workflows" / "release.yml"
    workflow = release_workflow.read_text(encoding="utf-8")
    assert 1 <= _job_timeout(workflow, "validate") <= 60
    assert 1 <= _job_timeout(workflow, "publish") <= 30


def test_release_timeout_guard_rejects_missing_and_non_integer_values() -> None:
    for workflow in (
        "jobs:\\n  validate:\\n    runs-on: ubuntu-latest",
        "jobs:\\n  publish:\\n    timeout-minutes: unlimited",
    ):
        job_name = "validate" if "validate:" in workflow else "publish"
        try:
            _job_timeout(workflow, job_name)
        except AssertionError:
            continue
        raise AssertionError("Release timeout guard accepted an absent or invalid timeout")


def test_release_timeout_guard_rejects_duplicate_job_level_values() -> None:
    workflow = (
        "jobs:\\n"
        "  validate:\\n"
        "    timeout-minutes: 45\\n"
        "    timeout-minutes: 60\\n"
    )
    try:
        _job_timeout(workflow, "validate")
    except AssertionError:
        return
    raise AssertionError("Release timeout guard accepted duplicate job-level timeout keys")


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
