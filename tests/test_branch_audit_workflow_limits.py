"""Regression guard for the read-only branch-audit workflow runtime."""

from pathlib import Path

import pytest

from workflow_job_timeouts import workflow_job_timeouts

AUDIT_WORKFLOW = (
    Path(__file__).parents[1] / ".github" / "workflows" / "prune-branches.yml"
)


def _audit_job_timeouts(workflow: str) -> dict[str, int]:
    """Parse branch-audit YAML and fail closed on invalid structure."""
    return workflow_job_timeouts(workflow, "Branch audit")


def test_every_branch_audit_job_has_a_bounded_runtime() -> None:
    workflow = AUDIT_WORKFLOW.read_text(encoding="utf-8")
    timeouts = _audit_job_timeouts(workflow)

    assert timeouts
    for job_name, timeout in timeouts.items():
        assert 1 <= timeout <= 10, (
            f"Branch-audit job {job_name!r} timeout must be between 1 and 10 minutes; "
            f"got {timeout}"
        )


def test_branch_audit_timeout_guard_rejects_missing_job_timeout() -> None:
    workflow = "jobs:\\n  audit:\\n    runs-on: ubuntu-latest\\n"
    with pytest.raises(AssertionError, match="audit"):
        _audit_job_timeouts(workflow)


def test_branch_audit_timeout_guard_rejects_non_integer_and_boolean_timeouts() -> None:
    for timeout in ("unlimited", "true"):
        workflow = f"jobs:\\n  audit:\\n    timeout-minutes: {timeout}\\n"
        with pytest.raises(AssertionError, match="audit"):
            _audit_job_timeouts(workflow)


def test_branch_audit_timeout_guard_rejects_malformed_yaml() -> None:
    with pytest.raises(AssertionError, match="valid YAML"):
        _audit_job_timeouts("jobs: [unclosed")


def test_branch_audit_timeout_guard_checks_each_job_independently() -> None:
    workflow = (
        "jobs:\\n"
        "  inventory:\\n"
        "    timeout-minutes: 5\\n"
        "  verification:\\n"
        "    timeout-minutes: 8\\n"
    )
    assert _audit_job_timeouts(workflow) == {"inventory": 5, "verification": 8}
