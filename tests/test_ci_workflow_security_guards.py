"""Fail-closed security regression guards for GitHub Actions workflows."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = {
    name: ROOT / ".github" / "workflows" / filename
    for name, filename in {
        "ci": "ci.yml",
        "release": "release.yml",
        "branch-audit": "prune-branches.yml",
    }.items()
}


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate explicit mapping keys."""


def _construct_unique_mapping(
    loader: _UniqueKeyLoader,
    node: yaml.nodes.MappingNode,
    deep: bool = False,
) -> dict[object, object]:
    explicit_keys: set[object] = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=deep)
        try:
            hash(key)
        except TypeError as error:
            raise yaml.constructor.ConstructorError(
                None,
                None,
                "unhashable mapping key",
                key_node.start_mark,
            ) from error
        if key in explicit_keys:
            raise yaml.constructor.ConstructorError(
                None,
                None,
                f"duplicate mapping key {key!r}",
                key_node.start_mark,
            )
        explicit_keys.add(key)

    loader.flatten_mapping(node)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _load_workflow(workflow: str) -> dict[object, object]:
    """Load a workflow safely and reject malformed or ambiguous YAML."""
    try:
        document = yaml.load(workflow, Loader=_UniqueKeyLoader)
    except yaml.constructor.ConstructorError as error:
        if "duplicate mapping key" in str(error):
            raise AssertionError("workflow must not contain duplicate mapping keys") from error
        raise AssertionError("workflow must be valid YAML") from error
    except yaml.YAMLError as error:
        raise AssertionError("workflow must be valid YAML") from error

    assert isinstance(document, dict), "workflow must be a YAML mapping"
    return document


def _jobs(document: dict[object, object]) -> dict[object, object]:
    jobs = document.get("jobs")
    assert isinstance(jobs, dict) and jobs, "workflow must define at least one job"
    return jobs


def _steps(job: object, name: str) -> list[dict[object, object]]:
    assert isinstance(job, dict), f"job {name!r} must be a mapping"
    steps = job.get("steps")
    assert isinstance(steps, list), f"job {name!r} must define steps"
    assert all(isinstance(step, dict) for step in steps), (
        f"every step in job {name!r} must be a mapping"
    )
    return steps


def test_every_github_action_uses_an_immutable_commit_pin() -> None:
    """Prevent mutable tags and branches from entering CI, Release, or audit workflows."""
    for name, path in WORKFLOWS.items():
        document = _load_workflow(path.read_text(encoding="utf-8"))
        references = [
            step["uses"]
            for job_name, job in _jobs(document).items()
            for step in _steps(job, str(job_name))
            if "uses" in step
        ]
        assert references, f"{name} workflow must declare its actions"
        for reference in references:
            assert isinstance(reference, str) and re.search(
                r"@[0-9a-f]{40}$", reference
            ), f"{name} workflow action is not pinned to a full commit SHA: {reference}"


def _checkout_steps(workflow: str) -> list[dict[object, object]]:
    document = _load_workflow(workflow)
    return [
        step
        for job_name, job in _jobs(document).items()
        for step in _steps(job, str(job_name))
        if isinstance(step.get("uses"), str)
        and step["uses"].startswith("actions/checkout@")
    ]


def test_every_checkout_disables_persisted_credentials() -> None:
    """Checkout must not leave the workflow token in the repository git config."""
    for name, path in WORKFLOWS.items():
        checkouts = _checkout_steps(path.read_text(encoding="utf-8"))
        assert checkouts, f"{name} workflow must explicitly declare checkout"
        for step in checkouts:
            options = step.get("with")
            assert isinstance(options, dict), f"{name} checkout must declare a with: mapping"
            assert options.get("persist-credentials") is False, (
                f"{name} checkout must set persist-credentials: false in its own step"
            )


def test_checkout_credential_guard_does_not_borrow_from_next_step() -> None:
    """A later step cannot satisfy the checkout step's credential requirement."""
    workflow = (
        "jobs:\n"
        "  audit:\n"
        "    steps:\n"
        "      - name: Checkout\n"
        "        uses: actions/checkout@0123456789abcdef0123456789abcdef01234567\n"
        "      - name: Later step\n"
        "        with:\n"
        "          persist-credentials: false\n"
    )
    checkouts = _checkout_steps(workflow)
    assert len(checkouts) == 1
    assert "persist-credentials" not in checkouts[0].get("with", {})


def _permission_maps(
    workflow: str,
) -> list[tuple[str | None, dict[str, str]]] | None:
    """Parse all workflow/job permission maps; reject malformed or unknown scopes."""
    try:
        document = _load_workflow(workflow)
    except AssertionError:
        return None

    maps: list[tuple[str | None, dict[str, str]]] = []

    def add_permissions(owner: str | None, permissions: object) -> bool:
        if not isinstance(permissions, dict) or not permissions:
            return False
        grants: dict[str, str] = {}
        for scope, level in permissions.items():
            if (
                not isinstance(scope, str)
                or not re.fullmatch(r"[a-z][a-z0-9-]*", scope)
                or not isinstance(level, str)
                or level not in {"read", "write", "none"}
            ):
                return False
            grants[scope] = level
        maps.append((owner, grants))
        return True

    if "permissions" in document and not add_permissions(None, document["permissions"]):
        return None

    jobs = document.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return None
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            return None
        if "permissions" in job and not add_permissions(str(job_name), job["permissions"]):
            return None

    return maps if maps else None


def _permissions_are_read_only(workflow: str) -> bool:
    """Fail closed unless every workflow/job permission map grants only read or none."""
    maps = _permission_maps(workflow)
    return maps is not None and all(
        level in {"read", "none"}
        for _, grants in maps
        for level in grants.values()
    )


def test_ci_workflow_uses_only_minimal_read_only_repository_permissions() -> None:
    """Keep CI's repository token read-only and reject job-level permission expansion."""
    workflow = WORKFLOWS["ci"].read_text(encoding="utf-8")
    expected = [(None, {"contents": "read"})]
    assert _permission_maps(workflow) == expected

    workflow_write = workflow.replace(
        "permissions:\n  contents: read",
        "permissions:\n  contents: write",
        1,
    )
    job_write = workflow.replace(
        "jobs:\n  quality:",
        "jobs:\n  quality:\n    permissions:\n      contents: write",
        1,
    )
    assert _permission_maps(workflow_write) != expected
    assert _permission_maps(job_write) != expected
    assert _permission_maps(workflow.replace("permissions:\n  contents: read\n", "", 1)) is None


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


def test_permission_guard_rejects_malformed_and_duplicate_yaml() -> None:
    with pytest.raises(AssertionError, match="valid YAML"):
        _load_workflow("jobs: [unclosed")
    duplicate = (
        "jobs:\n"
        "  audit:\n"
        "    timeout-minutes: 10\n"
        "    timeout-minutes: 20\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _load_workflow(duplicate)


def test_permission_guard_rejects_unhashable_mapping_keys() -> None:
    workflow = "jobs:\n  ? [unhashable]\n  : value\n"
    with pytest.raises(AssertionError, match="valid YAML"):
        _load_workflow(workflow)


def test_release_write_token_is_confined_to_artifact_publisher() -> None:
    """Only the artifact-only publish job may receive contents: write."""
    workflow = WORKFLOWS["release"].read_text(encoding="utf-8")
    document = _load_workflow(workflow)
    jobs = _jobs(document)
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
    validate_steps = _steps(validate, "validate")
    publish_steps = _steps(publish, "publish")
    assert not any(
        isinstance(step.get("uses"), str) and step["uses"].startswith("actions/checkout@")
        for step in publish_steps
    )
    assert any(
        isinstance(step.get("uses"), str)
        and step["uses"].startswith("actions/download-artifact@")
        for step in publish_steps
    )
    assert any(
        isinstance(step.get("run"), str) and "set(checksums) != release_files" in step["run"]
        for step in publish_steps
    )
    assert any(
        isinstance(step.get("uses"), str) and step["uses"].startswith("actions/checkout@")
        for step in validate_steps
    )

    expected_permissions = [
        (None, {"contents": "read"}),
        (
            "validate",
            {"contents": "read", "id-token": "write", "attestations": "write", "issues": "read"},
        ),
        ("publish", {"actions": "read", "attestations": "read", "contents": "write", "issues": "read"}),
    ]
    assert _permission_maps(workflow) == expected_permissions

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
    assert _permission_maps(inline_write) != expected_permissions


def test_ci_cancels_only_superseded_runs_and_release_queues_candidates() -> None:
    """CI may replace stale validation; Release must preserve pending candidates."""
    ci = _load_workflow(WORKFLOWS["ci"].read_text(encoding="utf-8"))
    release = _load_workflow(WORKFLOWS["release"].read_text(encoding="utf-8"))

    ci_concurrency = ci.get("concurrency")
    release_concurrency = release.get("concurrency")
    assert isinstance(ci_concurrency, dict)
    assert isinstance(release_concurrency, dict)
    assert ci_concurrency.get("cancel-in-progress") is True
    assert release_concurrency.get("queue") == "max"
    assert release_concurrency.get("cancel-in-progress") is not True


def test_branch_pruning_workflow_remains_read_only() -> None:
    """The branch audit must not gain ref-write capabilities or deletion commands."""
    workflow = WORKFLOWS["branch-audit"].read_text(encoding="utf-8")
    document = _load_workflow(workflow)

    assert _permissions_are_read_only(workflow)
    assert document.get("permissions") == {"contents": "read", "pull-requests": "read"}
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



def test_yaml_merge_keys_preserve_overrides_and_reject_explicit_duplicates() -> None:
    """Keep SafeLoader merge semantics without allowing duplicate explicit keys."""
    inherited = (
        "defaults: &defaults\n"
        "  timeout-minutes: 10\n"
        "jobs:\n"
        "  audit:\n"
        "    <<: *defaults\n"
    )
    document = _load_workflow(inherited)
    assert document["jobs"]["audit"]["timeout-minutes"] == 10

    override = (
        "defaults: &defaults\n"
        "  timeout-minutes: 10\n"
        "jobs:\n"
        "  audit:\n"
        "    <<: *defaults\n"
        "    timeout-minutes: 20\n"
    )
    document = _load_workflow(override)
    assert document["jobs"]["audit"]["timeout-minutes"] == 20

    duplicate = (
        "defaults: &defaults\n"
        "  timeout-minutes: 10\n"
        "jobs:\n"
        "  audit:\n"
        "    <<: *defaults\n"
        "    timeout-minutes: 20\n"
        "    timeout-minutes: 30\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _load_workflow(duplicate)


def test_duplicate_keys_are_rejected_inside_nested_workflow_mappings() -> None:
    """Duplicate detection must recurse into step metadata, not only top-level jobs."""
    workflow = (
        "jobs:\n"
        "  audit:\n"
        "    steps:\n"
        "      - name: Audit\n"
        "        env:\n"
        "          SAFE_MODE: '1'\n"
        "          SAFE_MODE: '0'\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _load_workflow(workflow)


def test_yaml_merge_keys_preserve_nested_step_environment_and_reject_duplicates() -> None:
    """Apply YAML anchor/alias merge semantics recursively inside a workflow step."""
    inherited = (
        "defaults: &safe_env\n"
        "  SAFE_MODE: '1'\n"
        "jobs:\n"
        "  audit:\n"
        "    steps:\n"
        "      - name: Audit\n"
        "        env:\n"
        "          <<: *safe_env\n"
        "          SAFE_MODE: '0'\n"
    )
    document = _load_workflow(inherited)
    step = document["jobs"]["audit"]["steps"][0]
    assert step["env"]["SAFE_MODE"] == "0"

    duplicate = (
        "defaults: &safe_env\n"
        "  SAFE_MODE: '1'\n"
        "jobs:\n"
        "  audit:\n"
        "    steps:\n"
        "      - name: Audit\n"
        "        env:\n"
        "          <<: *safe_env\n"
        "          SAFE_MODE: '0'\n"
        "          SAFE_MODE: '2'\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _load_workflow(duplicate)


def test_yaml_merge_sequence_uses_yaml_precedence_without_losing_other_defaults() -> None:
    """A merge sequence keeps YAML's first-map precedence and all non-overridden keys."""
    workflow = (
        "base: &base\n"
        "  timeout-minutes: 5\n"
        "  cancel-in-progress: false\n"
        "override: &override\n"
        "  timeout-minutes: 10\n"
        "  queue: max\n"
        "jobs:\n"
        "  audit:\n"
        "    <<: [*override, *base]\n"
    )
    document = _load_workflow(workflow)
    audit = document["jobs"]["audit"]
    assert audit == {
        "timeout-minutes": 10,
        "cancel-in-progress": False,
        "queue": "max",
    }

    duplicate = workflow.replace(
        "    <<: [*override, *base]\n",
        "    <<: [*override, *base]\n"
        "    timeout-minutes: 20\n"
        "    timeout-minutes: 30\n",
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _load_workflow(duplicate)


def test_ci_workflow_permissions_are_explicit_and_read_only() -> None:
    """Keep CI's token explicitly least-privileged at workflow and job scope."""
    workflow = WORKFLOWS["ci"].read_text(encoding="utf-8")
    document = _load_workflow(workflow)

    assert document.get("permissions") == {"contents": "read"}
    assert _permissions_are_read_only(workflow)

    elevated = workflow.replace(
        "permissions:\n  contents: read",
        "permissions:\n  contents: write",
        1,
    )
    assert not _permissions_are_read_only(elevated)

    missing = workflow.replace("permissions:\n  contents: read\n\n", "", 1)
    assert not _permissions_are_read_only(missing)


def _workflow_job_timeouts_are_bounded(
    workflow: str,
    *,
    minimum: int = 1,
    maximum: int = 60,
) -> bool:
    """Fail closed unless every job has an explicit, bounded integer timeout."""
    try:
        jobs = _jobs(_load_workflow(workflow))
    except AssertionError:
        return False

    for job in jobs.values():
        if not isinstance(job, dict):
            return False
        timeout = job.get("timeout-minutes")
        if (
            not isinstance(timeout, int)
            or isinstance(timeout, bool)
            or not minimum <= timeout <= maximum
        ):
            return False
    return True


def test_every_ci_job_has_an_explicit_bounded_timeout() -> None:
    """Prevent a workflow change from creating unbounded or runaway CI jobs."""
    for name, path in WORKFLOWS.items():
        workflow = path.read_text(encoding="utf-8")
        assert _workflow_job_timeouts_are_bounded(workflow), (
            f"{name} workflow jobs must declare integer timeout-minutes "
            "between 1 and 60"
        )


@pytest.mark.parametrize(
    ("timeout", "expected"),
    [
        ("timeout-minutes: 1", True),
        ("timeout-minutes: 60", True),
        ("timeout-minutes: 0", False),
        ("timeout-minutes: 61", False),
        ("timeout-minutes: '20'", False),
        ("timeout-minutes: true", False),
        ("", False),
    ],
)
def test_job_timeout_guard_fails_closed_on_unbounded_or_invalid_values(
    timeout: str,
    expected: bool,
) -> None:
    """Reject missing, non-integer, and out-of-policy job timeout values."""
    workflow = "jobs:\n  audit:\n    runs-on: ubuntu-latest\n"
    if timeout:
        workflow += f"    {timeout}\n"
    workflow += "    steps: []\n"

    assert _workflow_job_timeouts_are_bounded(workflow) is expected


def test_workflow_jobs_respect_role_specific_timeout_budgets() -> None:
    """Keep short-lived audit/publication jobs from inheriting the broad CI ceiling."""
    budgets = {
        ("ci", "quality"): 30,
        ("release", "validate"): 60,
        ("release", "publish"): 15,
        ("branch-audit", "audit"): 10,
    }
    for (workflow_name, job_name), maximum in budgets.items():
        workflow = WORKFLOWS[workflow_name].read_text(encoding="utf-8")
        jobs = _jobs(_load_workflow(workflow))
        job = jobs.get(job_name)
        assert isinstance(job, dict), (
            f"{workflow_name} workflow must declare the {job_name!r} job"
        )
        timeout = job.get("timeout-minutes")
        assert (
            isinstance(timeout, int)
            and not isinstance(timeout, bool)
            and 1 <= timeout <= maximum
        ), (
            f"{workflow_name}/{job_name} timeout-minutes must be an integer "
            f"between 1 and {maximum}, got {timeout!r}"
        )
