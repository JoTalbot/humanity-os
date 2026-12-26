"""Regression tests for bounded GitHub Release workflow job runtimes."""


RELEASE_WORKFLOW = __file__.replace(
    "/tests/test_release_workflow_limits.py", "/.github/workflows/release.yml"
)


def _job_timeout(workflow: str, job_name: str) -> int:
    lines = workflow.splitlines()
    header = f"  {job_name}:"
    in_job = False

    for line in lines:
        if line == header:
            in_job = True
            continue
        if in_job and line.startswith("  ") and not line.startswith("    ") and line.endswith(":"):
            break
        if in_job and line.startswith("    timeout-minutes: "):
            value = line.partition(":")[2].strip()
            assert value.isdecimal(), f"release {job_name!r} timeout must be an integer"
            return int(value)

    raise AssertionError(f"release workflow is missing a finite timeout for {job_name!r}")


def test_release_validation_has_a_finite_runtime_bound() -> None:
    with open(RELEASE_WORKFLOW, encoding="utf-8") as workflow_file:
        workflow = workflow_file.read()
    timeout = _job_timeout(workflow, "validate")
    assert 1 <= timeout <= 45


def test_release_publication_has_a_short_runtime_bound() -> None:
    with open(RELEASE_WORKFLOW, encoding="utf-8") as workflow_file:
        workflow = workflow_file.read()
    timeout = _job_timeout(workflow, "publish")
    assert 1 <= timeout <= 10
