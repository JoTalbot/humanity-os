"""Fail-closed security regression guards for GitHub Actions workflows."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = {
    name: ROOT / ".github" / "workflows" / filename
    for name, filename in {
        "ci": "ci.yml",
        "release": "release.yml",
        "branch-audit": "prune-branches.yml",
    }.items()
}


def _job_block(workflow: str, job: str, next_job: str | None = None) -> str:
    """Extract a top-level Actions job without adding a YAML parser dependency."""
    start = re.search(rf"(?m)^  {re.escape(job)}:\s*$", workflow)
    assert start, f"missing {job} job"
    end = (
        re.search(
            rf"(?m)^  {re.escape(next_job)}:\s*$",
            workflow[start.end() :],
        )
        if next_job
        else None
    )
    if next_job:
        assert end, f"missing {next_job} job after {job}"
        return workflow[start.start() : start.end() + end.start()]
    return workflow[start.start() :]


def test_every_github_action_uses_an_immutable_commit_pin() -> None:
    """Prevent mutable tags/branches from entering CI, release, or audit workflows."""
    for name, path in WORKFLOWS.items():
        text = path.read_text(encoding="utf-8")
        references = re.findall(r"(?m)^\s*uses:\s*([^\s#]+)", text)
        assert references, f"{name} workflow must declare its actions"
        for reference in references:
            assert re.search(r"@[0-9a-f]{40}$", reference), (
                f"{name} workflow action is not pinned to a full commit SHA: {reference}"
            )


def _step_block(lines: list[str], index: int) -> str:
    """Return only the step containing a given uses: line."""
    uses_indent = len(lines[index]) - len(lines[index].lstrip())
    step_indent = uses_indent - 2
    assert step_indent >= 0, "step uses: key must be nested under a list item"
    start = next(
        (
            candidate
            for candidate in range(index, -1, -1)
            if len(lines[candidate]) - len(lines[candidate].lstrip()) == step_indent
            and lines[candidate].lstrip().startswith("- ")
        ),
        None,
    )
    assert start is not None, "checkout must belong to a workflow step"
    end = next(
        (
            candidate
            for candidate in range(index + 1, len(lines))
            if len(lines[candidate]) - len(lines[candidate].lstrip()) == step_indent
            and lines[candidate].lstrip().startswith("- ")
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


def test_every_checkout_disables_persisted_credentials() -> None:
    """Checkout must not leave the workflow token in the repository git config."""
    for name, path in WORKFLOWS.items():
        lines = path.read_text(encoding="utf-8").splitlines()
        checkout_indexes = [
            index
            for index, line in enumerate(lines)
            if re.match(r"(?i)^\s*uses:\s*actions/checkout@", line)
        ]
        assert checkout_indexes, f"{name} workflow must explicitly declare checkout"
        for index in checkout_indexes:
            step = _step_block(lines, index)
            assert re.search(r"(?m)^\s+with:\s*$", step), (
                f"{name} checkout must declare a with: block"
            )
            assert re.search(
                r"(?m)^\s+persist-credentials:\s*false\s*$", step
            ), f"{name} checkout must set persist-credentials: false"


def test_checkout_credential_guard_does_not_borrow_from_next_step() -> None:
    """A later step cannot satisfy the checkout step's credential requirement."""
    lines = [
        "      - name: Checkout",
        "        uses: actions/checkout@0123456789abcdef0123456789abcdef01234567",
        "      - name: Later step",
        "        with:",
        "          persist-credentials: false",
    ]
    checkout = _step_block(lines, 1)
    assert "persist-credentials: false" not in checkout


def _permission_maps(
    workflow: str,
) -> list[tuple[str | None, dict[str, str]]] | None:
    """Parse every block permission map; reject inline, malformed, or unknown values."""
    lines = workflow.splitlines()
    maps: list[tuple[str | None, dict[str, str]]] = []
    in_jobs = False
    current_job: str | None = None

    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())

        if indent == 0:
            if stripped == "jobs:":
                in_jobs = True
                current_job = None
            else:
                in_jobs = False
                current_job = None
        elif in_jobs and indent == 2 and re.fullmatch(r"[a-zA-Z0-9_-]+:", stripped):
            current_job = stripped[:-1]

        if not re.match(r"^ *permissions:", line):
            continue
        header = re.fullmatch(r"(?P<indent> *)permissions:\s*(?:#.*)?", line)
        if not header:
            return None

        parent_indent = len(header.group("indent"))
        grants: dict[str, str] = {}
        for candidate in lines[index + 1 :]:
            if not candidate.strip() or candidate.lstrip().startswith("#"):
                continue
            child_indent = len(candidate) - len(candidate.lstrip())
            if child_indent <= parent_indent:
                break
            entry = re.fullmatch(
                " " * (parent_indent + 2)
                + r"(?P<scope>[a-z][a-z0-9-]*):\s*"
                + r"(?P<level>read|write|none)\s*(?:#.*)?",
                candidate,
            )
            if not entry or entry.group("scope") in grants:
                return None
            grants[entry.group("scope")] = entry.group("level")
        if not grants:
            return None
        maps.append((current_job if in_jobs else None, grants))

    return maps if maps else None


def _permissions_are_read_only(workflow: str) -> bool:
    """Fail closed unless every workflow/job permission map grants only read or none."""
    maps = _permission_maps(workflow)
    return maps is not None and all(
        level in {"read", "none"}
        for _, grants in maps
        for level in grants.values()
    )


def test_branch_audit_permission_guard_rejects_write_scope_mutations() -> None:
    """Reject write grants at workflow and job level, including unknown future scopes."""
    safe = (
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  audit:\n"
        "    permissions:\n"
        "      contents: read\n"
    )
    assert _permissions_are_read_only(safe)
    workflow_write = safe.replace("  contents: read", "  contents: write", 1)
    job_write = safe.replace(
        "      contents: read", "      unknown-future-scope: write\n      contents: read"
    )
    inline_job_write = safe.replace(
        "    permissions:\n      contents: read",
        "    permissions: { checks: write }",
    )
    assert not _permissions_are_read_only(workflow_write)
    assert not _permissions_are_read_only(job_write)
    assert not _permissions_are_read_only(inline_job_write)


def test_release_write_token_is_confined_to_artifact_publisher() -> None:
    """Only the artifact-only publish job may receive contents: write."""
    workflow = WORKFLOWS["release"].read_text(encoding="utf-8")
    validate = _job_block(workflow, "validate", "publish")
    publish = _job_block(workflow, "publish")

    assert re.search(r"(?m)^    permissions:\n      contents: read\s*$", validate)
    assert "contents: write" not in validate
    assert re.search(r"(?m)^    permissions:\n      actions: read\n      contents: write\s*$", publish)
    assert "actions/checkout@" not in publish
    assert "actions/download-artifact@" in publish
    assert "sha256sum --check SHA256SUMS" in publish
    expected_permissions = [
        (None, {"contents": "read"}),
        ("validate", {"contents": "read"}),
        ("publish", {"actions": "read", "contents": "write"}),
    ]
    assert _permission_maps(workflow) == expected_permissions

    # Mutation fixtures prove no other job/scope or inline map can gain write.
    unexpected_job = workflow.replace(
        "  publish:\n",
        "  unexpected:\n    permissions:\n      future-scope: write\n  publish:\n",
    )
    publisher_write = workflow.replace(
        "      actions: read",
        "      actions: write",
        1,
    )
    inline_write = workflow.replace(
        "    permissions:\n      contents: read",
        "    permissions: { contents: write }",
        1,
    )
    assert _permission_maps(unexpected_job) != expected_permissions
    assert _permission_maps(publisher_write) != expected_permissions
    assert _permission_maps(inline_write) is None


def test_ci_cancels_only_superseded_runs_and_release_queues_candidates() -> None:
    """CI may replace stale validation; release publication must preserve candidates."""
    ci = WORKFLOWS["ci"].read_text(encoding="utf-8")
    release = WORKFLOWS["release"].read_text(encoding="utf-8")

    assert "cancel-in-progress: true" in ci
    assert "queue: max" in release
    assert "cancel-in-progress: true" not in release


def test_branch_pruning_workflow_remains_read_only() -> None:
    """The branch audit must not gain ref-write capabilities or deletion commands."""
    workflow = WORKFLOWS["branch-audit"].read_text(encoding="utf-8")

    assert _permissions_are_read_only(workflow)
    assert re.search(r"(?m)^  contents: read\s*$", workflow)
    assert re.search(r"(?m)^  pull-requests: read\s*$", workflow)
    assert "contents: write" not in workflow
    assert "git push" not in workflow
    assert "git branch -D" not in workflow
    assert "git update-ref -d" not in workflow
    destructive_api_patterns = (
        r"(?i)--method\s+DELETE\b",
        r"(?i)-X\s+DELETE\b",
        r"(?i)method\s*=\s*['\"]DELETE['\"]",
        r"(?i)requests\.delete\s*\(",
    )
    for pattern in destructive_api_patterns:
        assert not re.search(pattern, workflow), (
            f"branch audit must not call destructive API methods: {pattern}"
        )
