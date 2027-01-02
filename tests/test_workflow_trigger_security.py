"""Security regressions for GitHub Actions workflow event boundaries."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict[str, object]:
    document = yaml.load(
        (WORKFLOWS / name).read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(document, dict), f"{name} must be a YAML mapping"
    return document


def _events(document: dict[str, object]) -> dict[str, object]:
    events = document.get("on")
    assert isinstance(events, dict) and events, "workflow must declare explicit events"
    return events


def _assert_exact_events(document: dict[str, object], expected: set[str]) -> None:
    events = _events(document)
    assert set(events) == expected, (
        f"workflow events must be exactly {sorted(expected)}, got {sorted(events)}"
    )


def test_ci_uses_pull_request_not_pull_request_target() -> None:
    """Untrusted PR code must never run in a privileged pull_request_target context."""
    ci = _workflow("ci.yml")
    _assert_exact_events(ci, {"pull_request", "push", "workflow_dispatch"})
    events = _events(ci)

    pull_request = events["pull_request"]
    assert isinstance(pull_request, dict)
    assert pull_request.get("branches") == [
        "main",
        "workspaces/**",
        "test/**",
        "fix/**",
        "agent-9/**",
        "agent-*/**",
        "merge/**",
    ]

    push = events["push"]
    assert isinstance(push, dict)
    assert push.get("branches") == [
        "main",
        "docs/reconcile-document-intelligence-status",
        "workspaces/**",
        "ci/validate-workspace-integration-branches",
    ]


def test_release_is_restricted_to_version_tags_and_manual_dispatch() -> None:
    """Release publication must not be triggerable by PR, branch, or generic events."""
    release = _workflow("release.yml")
    _assert_exact_events(release, {"push", "workflow_dispatch"})
    events = _events(release)

    push = events["push"]
    assert isinstance(push, dict)
    assert push == {"tags": ["v*"]}

    dispatch = events["workflow_dispatch"]
    assert isinstance(dispatch, dict)
    inputs = dispatch.get("inputs")
    assert isinstance(inputs, dict)
    version = inputs.get("version")
    assert isinstance(version, dict)
    assert version.get("required") == "true"
    assert version.get("type") == "string"


def test_read_only_branch_audit_is_manual_only() -> None:
    """The branch inventory workflow must not run automatically on repository events."""
    audit = _workflow("prune-branches.yml")
    _assert_exact_events(audit, {"workflow_dispatch"})
    dispatch = _events(audit)["workflow_dispatch"]
    assert isinstance(dispatch, dict)
    inputs = dispatch.get("inputs")
    assert isinstance(inputs, dict)
    confirm = inputs.get("confirm")
    assert isinstance(confirm, dict)
    assert confirm.get("required") == "true"
    assert confirm.get("type") == "string"


def test_security_guard_rejects_privileged_or_automatic_trigger_mutations() -> None:
    ci = _workflow("ci.yml")
    _events(ci)["pull_request_target"] = _events(ci)["pull_request"]
    with pytest.raises(AssertionError, match="workflow events"):
        _assert_exact_events(ci, {"pull_request", "push", "workflow_dispatch"})

    release = _workflow("release.yml")
    _events(release)["pull_request"] = {}
    with pytest.raises(AssertionError, match="workflow events"):
        _assert_exact_events(release, {"push", "workflow_dispatch"})

    audit = _workflow("prune-branches.yml")
    _events(audit)["schedule"] = [{"cron": "0 * * * *"}]
    with pytest.raises(AssertionError, match="workflow events"):
        _assert_exact_events(audit, {"workflow_dispatch"})


def test_security_guard_rejects_ci_branch_filter_widening() -> None:
    ci = _workflow("ci.yml")
    events = _events(ci)
    pull_request = events["pull_request"]
    push = events["push"]
    assert isinstance(pull_request, dict) and isinstance(push, dict)

    pull_request["branches"].append("**")
    with pytest.raises(AssertionError, match="pull_request branch filter"):
        assert pull_request.get("branches") == [
            "main",
            "workspaces/**",
            "test/**",
            "fix/**",
            "agent-9/**",
            "agent-*/**",
            "merge/**",
        ], "pull_request branch filter must remain explicit"

    push["branches"].append("**")
    with pytest.raises(AssertionError, match="push branch filter"):
        assert push.get("branches") == [
            "main",
            "docs/reconcile-document-intelligence-status",
            "workspaces/**",
            "ci/validate-workspace-integration-branches",
        ], "push branch filter must remain explicit"
