"""Keep the release-readiness CI inventory synchronized with the live workflow."""

from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
RELEASE_READINESS = ROOT / "docs" / "RELEASE_READINESS.md"


def test_release_readiness_lists_every_ci_quality_step_in_workflow_order() -> None:
    workflow = yaml.load(
        CI_WORKFLOW.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict), "CI workflow must be a YAML mapping"

    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "CI workflow must declare jobs"
    quality = jobs.get("quality")
    assert isinstance(quality, dict), "CI workflow must declare the quality job"

    steps = quality.get("steps")
    assert isinstance(steps, list), "CI quality job must declare steps"
    names = [step.get("name") for step in steps if isinstance(step, dict)]
    assert len(names) == len(steps), "every CI quality step must have a mapping"
    assert all(isinstance(name, str) and name.strip() for name in names), (
        "every CI quality step must have a non-empty name"
    )
    assert len(names) == 15, (
        "update the release-readiness inventory and this expected count "
        "when the CI quality sequence intentionally changes"
    )

    documentation = RELEASE_READINESS.read_text(encoding="utf-8")
    assert "full quality job has 15 steps" in documentation

    expected_inventory = [
        f"{index}. `{name}`"
        for index, name in enumerate(names, start=1)
    ]
    positions = [documentation.find(entry) for entry in expected_inventory]
    assert all(position >= 0 for position in positions), (
        "release readiness must enumerate every CI quality step by its exact name"
    )
    assert positions == sorted(positions), (
        "release-readiness CI step inventory must preserve workflow order"
    )



def test_release_readiness_documents_exact_release_job_permissions() -> None:
    release_path = ROOT / ".github" / "workflows" / "release.yml"
    workflow = yaml.load(
        release_path.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict), "Release workflow must be a YAML mapping"
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "Release workflow must declare jobs"
    validate = jobs.get("validate")
    publish = jobs.get("publish")
    assert isinstance(validate, dict) and isinstance(publish, dict)

    assert validate.get("permissions") == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
        "issues": "read",
    }
    assert publish.get("permissions") == {
        "actions": "read",
        "attestations": "read",
        "contents": "write",
        "issues": "read",
    }

    documentation = RELEASE_READINESS.read_text(encoding="utf-8")
    assert (
        "`contents: read`, `id-token: write`, `attestations: write`, and `issues: read`"
        in documentation
    )
    assert (
        "`actions: read`, `attestations: read`, `contents: write`, and `issues: read`"
        in documentation
    )
    assert "has `contents: read` only" not in documentation
    assert "receives only `actions: read` and `contents: write`" not in documentation
