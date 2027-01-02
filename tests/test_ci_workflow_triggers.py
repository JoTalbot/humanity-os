"""Regression guards for the CI workflow trigger contract."""

from pathlib import Path

import yaml

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict[str, object]:
    workflow = yaml.load(
        CI_WORKFLOW.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict), "CI workflow must be a YAML mapping"
    return workflow


def test_ci_runs_for_agent_pull_requests_and_mainline_pushes() -> None:
    """Keep feature PR validation enabled without broadening push validation."""
    triggers = _workflow().get("on")
    assert isinstance(triggers, dict), "CI workflow must declare event triggers"
    assert set(triggers) == {"pull_request", "push", "workflow_dispatch"}

    pull_request = triggers["pull_request"]
    assert isinstance(pull_request, dict)
    pr_branches = pull_request.get("branches")
    assert isinstance(pr_branches, list)
    assert "main" in pr_branches
    assert "agent-9/**" in pr_branches
    assert "agent-*/**" in pr_branches

    push = triggers["push"]
    assert isinstance(push, dict)
    push_branches = push.get("branches")
    assert isinstance(push_branches, list)
    assert "main" in push_branches
    assert "agent-9/**" not in push_branches
    assert "agent-*/**" not in push_branches, (
        "feature-branch pushes must not start redundant full CI runs"
    )


def test_ci_keeps_manual_dispatch_without_implicit_scheduled_runs() -> None:
    """Keep full-CI dispatch explicit and avoid an unreviewed schedule trigger."""
    triggers = _workflow().get("on")
    assert isinstance(triggers, dict)
    assert "workflow_dispatch" in triggers
    assert "schedule" not in triggers
    assert "workflow_run" not in triggers


def test_ci_trigger_guard_rejects_missing_agent_pull_request_coverage() -> None:
    """A future trigger edit must not silently stop validating Agent 9 PRs."""
    workflow = _workflow()
    triggers = workflow.get("on")
    assert isinstance(triggers, dict)
    pull_request = triggers.get("pull_request")
    assert isinstance(pull_request, dict)
    branches = pull_request.get("branches")
    assert isinstance(branches, list)

    assert "agent-9/**" in branches, (
        "CI pull_request trigger must include Agent 9 feature branches"
    )
