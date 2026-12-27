"""Regression guards for the CI workflow's least-privilege token contract."""

from pathlib import Path

import pytest
import yaml

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


def _has_least_privilege_permissions(workflow: str) -> bool:
    """Fail closed unless CI grants only contents: read at workflow scope."""
    try:
        document = yaml.load(workflow, Loader=yaml.BaseLoader)
    except yaml.YAMLError:
        return False

    if not isinstance(document, dict):
        return False

    permissions = document.get("permissions")
    if permissions != {"contents": "read"}:
        return False

    jobs = document.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return False

    for job in jobs.values():
        if not isinstance(job, dict) or "permissions" in job:
            return False

    return True


def test_ci_workflow_grants_only_read_only_contents_permission() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")

    assert _has_least_privilege_permissions(workflow), (
        "CI must declare only workflow-level contents: read and no job-level overrides"
    )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda text: text.replace("  contents: read", "  contents: write", 1),
        lambda text: text.replace(
            "  contents: read\n",
            "  contents: read\n  id-token: write\n",
            1,
        ),
        lambda text: text.replace(
            "  quality:\n",
            "  quality:\n    permissions:\n      contents: write\n",
            1,
        ),
    ],
    ids=("workflow-write", "additional-write-scope", "job-write-override"),
)
def test_ci_permission_guard_rejects_write_capability_mutations(mutation) -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")

    assert not _has_least_privilege_permissions(mutation(workflow))


def test_ci_permission_guard_fails_closed_for_malformed_or_non_mapping_yaml() -> None:
    assert not _has_least_privilege_permissions("permissions: [")
    assert not _has_least_privilege_permissions("- not-a-workflow-mapping")
