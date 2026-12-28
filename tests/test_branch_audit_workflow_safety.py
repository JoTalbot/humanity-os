"""Security contract tests for the read-only merged-branch audit workflow."""

import re
from pathlib import Path

import yaml

WORKFLOW_PATH = (
    Path(__file__).parents[1] / ".github" / "workflows" / "prune-branches.yml"
)


def _workflow() -> dict[str, object]:
    workflow = yaml.load(
        WORKFLOW_PATH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    assert isinstance(workflow, dict), "branch-audit workflow must be a YAML mapping"
    return workflow


def _audit_script() -> str:
    jobs = _workflow().get("jobs")
    assert isinstance(jobs, dict)
    audit = jobs.get("audit")
    assert isinstance(audit, dict)
    steps = audit.get("steps")
    assert isinstance(steps, list)
    step = next(
        (
            item
            for item in steps
            if isinstance(item, dict)
            and item.get("name")
            == "List merged branch candidates without changing refs"
        ),
        None,
    )
    assert isinstance(step, dict), "read-only branch inventory step must exist"
    script = step.get("run")
    assert isinstance(script, str)
    return script


def test_branch_audit_workflow_has_only_read_permissions() -> None:
    permissions = _workflow().get("permissions")
    assert permissions == {
        "contents": "read",
        "pull-requests": "read",
    }, "branch inventory must not receive repository write permissions"


def test_branch_audit_checkout_does_not_persist_credentials() -> None:
    jobs = _workflow().get("jobs")
    assert isinstance(jobs, dict)
    audit = jobs.get("audit")
    assert isinstance(audit, dict)
    steps = audit.get("steps")
    assert isinstance(steps, list)
    checkout = next(
        (
            item
            for item in steps
            if isinstance(item, dict)
            and item.get("uses", "").startswith("actions/checkout@")
        ),
        None,
    )
    assert isinstance(checkout, dict)
    options = checkout.get("with")
    assert isinstance(options, dict)
    assert options.get("persist-credentials") == "false"


def test_branch_audit_script_contains_no_remote_ref_mutation_commands() -> None:
    script = _audit_script()
    forbidden = (
        r"\bgit\s+(?:push|update-ref|tag|branch\s+-D)\b",
        r"\bgh\s+api\b[^\n]*-X\s+(?:DELETE|PATCH|POST|PUT)\b",
        r"\burlopen\s*\([^\n]*method\s*=\s*['\"](?:DELETE|PATCH|POST|PUT)",
    )
    for pattern in forbidden:
        assert re.search(pattern, script, flags=re.IGNORECASE) is None, (
            f"read-only branch audit must not contain a mutating command: {pattern}"
        )


def test_branch_audit_rechecks_open_pr_heads_before_printing_candidates() -> None:
    script = _audit_script()
    refresh = script.index('final_open_prs = paginated("pulls", state="open")')
    protected = script.index(
        "newly_protected = sorted(set(candidates) & final_protected)"
    )
    report = script.index(
        'print("Merged branch candidates (advisory only; no deletion is available):")'
    )
    assert refresh < protected < report, (
        "candidate output must follow a fresh open-PR inventory and protection recheck"
    )


def test_branch_audit_requires_explicit_read_only_confirmation() -> None:
    script = _audit_script()
    assert 'os.environ["CONFIRM"] != "AUDIT_ONLY"' in script
    assert "Confirmation mismatch; no audit performed." in script



def test_branch_audit_script_rejects_http_write_method_overrides() -> None:
    script = _audit_script()
    forbidden = (
        r"\bgh\s+api\b[\s\S]{0,300}?(?:-X|--method(?:=|\s+))\s*(?:DELETE|PATCH|POST|PUT)\b",
        r"\bcurl\b[^\n]*(?:-X|--request)\s*(?:DELETE|PATCH|POST|PUT)\b",
        r"\brequests\.(?:delete|patch|post|put)\s*\(",
        r"\bhttpx\.(?:delete|patch|post|put)\s*\(",
        r"\bmethod\s*=\s*['\"](?:DELETE|PATCH|POST|PUT)['\"]",
    )
    for pattern in forbidden:
        assert re.search(pattern, script, flags=re.IGNORECASE) is None, (
            f"read-only branch audit must not issue HTTP mutations: {pattern}"
        )


def test_branch_audit_confirmation_is_required_and_passed_as_environment_data() -> None:
    """Treat the manual confirmation as data, never interpolate it into shell code."""
    workflow = _workflow()
    triggers = workflow.get("on")
    assert isinstance(triggers, dict)
    dispatch = triggers.get("workflow_dispatch")
    assert isinstance(dispatch, dict)
    inputs = dispatch.get("inputs")
    assert isinstance(inputs, dict)
    confirm = inputs.get("confirm")
    assert isinstance(confirm, dict)
    assert confirm.get("required") == "true"
    assert confirm.get("type") == "string"
    assert "default" not in confirm, (
        "manual branch audit must never receive an implicit confirmation default"
    )

    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict)
    audit = jobs.get("audit")
    assert isinstance(audit, dict)
    steps = audit.get("steps")
    assert isinstance(steps, list)
    step = next(
        (
            item
            for item in steps
            if isinstance(item, dict)
            and item.get("name")
            == "List merged branch candidates without changing refs"
        ),
        None,
    )
    assert isinstance(step, dict)
    environment = step.get("env")
    assert isinstance(environment, dict)
    assert environment.get("CONFIRM") == "${{ inputs.confirm }}"

    script = step.get("run")
    assert isinstance(script, str)
    assert "${{ inputs.confirm }}" not in script, (
        "untrusted dispatch input must not be interpolated into the script body"
    )
    assert 'os.environ["CONFIRM"] != "AUDIT_ONLY"' in script


def test_branch_audit_job_has_a_short_finite_timeout() -> None:
    jobs = _workflow().get("jobs")
    assert isinstance(jobs, dict)
    audit = jobs.get("audit")
    assert isinstance(audit, dict)
    timeout = audit.get("timeout-minutes")
    assert isinstance(timeout, str) and timeout.isdecimal(), (
        "manual branch inventory must have an explicit integer job timeout"
    )
    assert 1 <= int(timeout) <= 10, (
        "read-only branch inventory must remain bounded to at most 10 minutes"
    )


def test_branch_audit_requests_are_queued_without_cancellation() -> None:
    concurrency = _workflow().get("concurrency")
    assert isinstance(concurrency, dict)
    assert concurrency.get("group") == "${{ github.workflow }}", (
        "manual inventory snapshots must share one workflow-scoped queue"
    )
    assert concurrency.get("queue") == "max", (
        "pending audit requests must be preserved rather than superseded"
    )
    assert concurrency.get("cancel-in-progress") in (None, "false"), (
        "a newer inventory request must not cancel an active audit"
    )

