"""Fail-closed regression guards for the read-only merged-branch audit workflow."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "prune-branches.yml"


def _workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _audit_script(workflow: str) -> str:
    match = re.search(
        r"(?ms)^          python - <<'PY'\n(?P<script>.*?)^          PY$",
        workflow,
    )
    assert match is not None, "branch audit must have one embedded Python script"
    return match.group("script")


def test_branch_audit_is_manual_confirmed_and_read_only() -> None:
    workflow = _workflow()

    assert re.search(r"(?ms)^on:\n  workflow_dispatch:\n", workflow)
    assert "confirm:" in workflow
    assert "AUDIT_ONLY" in workflow
    assert "contents: read\n  pull-requests: read" in workflow
    assert not re.search(r"(?m)^  (push|pull_request|schedule):", workflow)
    assert "timeout-minutes: 5" in workflow
    assert "persist-credentials: false" in workflow


def test_branch_audit_never_uses_a_write_or_delete_operation() -> None:
    workflow = _workflow()
    script = _audit_script(workflow)

    # The only remote Git operations must be fetches into local audit refs.
    assert '["git", "fetch", "origin"' in script
    assert "git push" not in script
    assert "git branch -D" not in script
    assert "git update-ref" not in script
    assert "gh api" not in script
    destructive_request = r"(?i)\b(method\s*=\s*DELETE|request\.delete|deleteRef|delete_ref)\b"
    assert not re.search(destructive_request, script)
    assert "READ-ONLY AUDIT: no remote refs are modified or deleted." in script


def test_branch_audit_fails_closed_on_incomplete_repository_inventory() -> None:
    script = _audit_script(_workflow())

    assert 'repo_info.get("default_branch") != "main"' in script
    assert "Branch inventory contains incomplete metadata" in script
    assert "Open PR inventory contains incomplete metadata" in script
    assert "Open PR has incomplete head metadata" in script
    assert "Open PR has incomplete head repository metadata" in script
    assert "Cannot fetch main; aborting audit" in script


def test_branch_audit_refreshes_open_pr_protection_before_reporting_candidates() -> None:
    script = _audit_script(_workflow())

    first_scan = script.index('open_prs = paginated("pulls", state="open")')
    final_scan = script.index('final_open_prs = paginated("pulls", state="open")')
    candidate_heading = "Merged branch candidates (advisory only; no deletion is available):"
    candidate_output = script.index(candidate_heading)

    assert first_scan < final_scan < candidate_output
    assert "newly_protected = sorted(set(candidates) & final_protected)" in script
    assert "candidates = [name for name in candidates if name not in final_protected]" in script
    assert "ADVISORY ONLY: inventory can become stale immediately after this run." in script
    assert "Never use this output as deletion authorization" in script


def test_branch_audit_runs_are_serialized_without_cancelling_queued_audits() -> None:
    workflow = _workflow()

    assert re.search(
        r"(?ms)^concurrency:\n  group: \\$\\{\\{ github\\.workflow \\}\\}\\n  queue: max$",
        workflow,
    )
    assert "cancel-in-progress: true" not in workflow
