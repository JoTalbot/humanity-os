"""Least-privilege regressions for GitHub Actions workflow permissions."""

from copy import deepcopy
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


class _UniqueKeyLoader(yaml.SafeLoader):
    """Base YAML loader that rejects duplicate mapping keys instead of overwriting them."""


def _validate_explicit_mapping_keys(
    loader: _UniqueKeyLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> None:
    """Reject duplicate explicit keys without mistaking YAML merge overrides for duplicates."""
    explicit_keys: set[object] = set()
    for key_node, value_node in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            if isinstance(value_node, yaml.MappingNode):
                _validate_explicit_mapping_keys(loader, value_node, deep)
            elif isinstance(value_node, yaml.SequenceNode):
                for merged_node in value_node.value:
                    if isinstance(merged_node, yaml.MappingNode):
                        _validate_explicit_mapping_keys(loader, merged_node, deep)
            continue

        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in explicit_keys
            explicit_keys.add(key)
        except TypeError as error:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "unhashable mapping key",
                key_node.start_mark,
            ) from error
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"duplicate key {key!r}",
                key_node.start_mark,
            )


def _construct_unique_mapping(
    loader: _UniqueKeyLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> dict[object, object]:
    _validate_explicit_mapping_keys(loader, node, deep)
    # SafeLoader applies YAML merge precedence: explicit keys override inherited keys.
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _parse_workflow(content: str, name: str) -> dict[str, object]:
    document = yaml.load(content, Loader=_UniqueKeyLoader)
    assert isinstance(document, dict), f"{name} must be a YAML mapping"
    return document


def _workflow(name: str) -> dict[str, object]:
    return _parse_workflow(
        (WORKFLOWS / name).read_text(encoding="utf-8"),
        name,
    )


def _permissions(document: dict[str, object]) -> dict[str, object]:
    permissions = document.get("permissions")
    assert isinstance(permissions, dict), "workflow must declare explicit permissions"
    return permissions


def _assert_exact_permissions(
    actual: dict[str, object],
    expected: dict[str, str],
    *,
    scope: str,
) -> None:
    assert actual == expected, (
        f"{scope} permissions must be exactly {expected}, got {actual}"
    )


def test_workflow_parser_rejects_malformed_yaml() -> None:
    with pytest.raises(yaml.YAMLError):
        _parse_workflow("permissions: [read", "malformed.yml")


def test_workflow_parser_rejects_non_mapping_documents() -> None:
    with pytest.raises(AssertionError, match="must be a YAML mapping"):
        _parse_workflow("- not-a-workflow-mapping", "list.yml")


def test_workflow_parser_rejects_duplicate_mapping_keys() -> None:
    duplicate = "permissions:\n  contents: read\n  contents: write\n"
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key"):
        _parse_workflow(duplicate, "duplicate.yml")


def test_ci_workflow_has_read_only_repository_permissions() -> None:
    ci = _workflow("ci.yml")
    _assert_exact_permissions(
        _permissions(ci),
        {"contents": "read"},
        scope="CI workflow",
    )


def test_branch_inventory_workflow_is_read_only() -> None:
    audit = _workflow("prune-branches.yml")
    _assert_exact_permissions(
        _permissions(audit),
        {"contents": "read", "pull-requests": "read"},
        scope="branch audit workflow",
    )


def test_release_permissions_are_scoped_to_the_required_jobs() -> None:
    release = _workflow("release.yml")
    _assert_exact_permissions(
        _permissions(release),
        {"contents": "read"},
        scope="release workflow",
    )

    jobs = release.get("jobs")
    assert isinstance(jobs, dict)
    validate = jobs.get("validate")
    publish = jobs.get("publish")
    assert isinstance(validate, dict) and isinstance(publish, dict)

    validate_permissions = validate.get("permissions")
    publish_permissions = publish.get("permissions")
    assert isinstance(validate_permissions, dict)
    assert isinstance(publish_permissions, dict)

    _assert_exact_permissions(
        validate_permissions,
        {
            "contents": "read",
            "id-token": "write",
            "attestations": "write",
            "issues": "read",
        },
        scope="release validation job",
    )
    _assert_exact_permissions(
        publish_permissions,
        {
            "actions": "read",
            "attestations": "read",
            "contents": "write",
            "issues": "read",
        },
        scope="release publication job",
    )


def test_permission_guards_reject_unneeded_write_scopes() -> None:
    ci = deepcopy(_workflow("ci.yml"))
    _permissions(ci)["contents"] = "write"
    with pytest.raises(AssertionError, match="CI workflow permissions"):
        _assert_exact_permissions(
            _permissions(ci),
            {"contents": "read"},
            scope="CI workflow",
        )

    audit = deepcopy(_workflow("prune-branches.yml"))
    _permissions(audit)["contents"] = "write"
    with pytest.raises(AssertionError, match="branch inventory workflow permissions"):
        _assert_exact_permissions(
            _permissions(audit),
            {"contents": "read", "pull-requests": "read"},
            scope="branch inventory workflow",
        )

    release = deepcopy(_workflow("release.yml"))
    jobs = release["jobs"]
    jobs["validate"]["permissions"]["contents"] = "write"
    with pytest.raises(AssertionError, match="release validation job permissions"):
        _assert_exact_permissions(
            jobs["validate"]["permissions"],
            {
                "contents": "read",
                "id-token": "write",
                "attestations": "write",
                "issues": "read",
            },
            scope="release validation job",
        )

    jobs["publish"]["permissions"]["packages"] = "write"
    with pytest.raises(AssertionError, match="release publication job permissions"):
        _assert_exact_permissions(
            jobs["publish"]["permissions"],
            {
                "actions": "read",
                "attestations": "read",
                "contents": "write",
                "issues": "read",
            },
            scope="release publication job",
        )


def test_ci_and_branch_audit_jobs_cannot_widen_workflow_permissions() -> None:
    for name, expected in (
        ("ci.yml", {"contents": "read"}),
        ("prune-branches.yml", {"contents": "read", "pull-requests": "read"}),
    ):
        workflow = _workflow(name)
        jobs = workflow.get("jobs")
        assert isinstance(jobs, dict), f"{name} must declare jobs"
        for job_name, job in jobs.items():
            assert isinstance(job, dict), f"{name}:{job_name} must be a mapping"
            override = job.get("permissions")
            if override is not None:
                assert isinstance(override, dict), (
                    f"{name}:{job_name} permissions must be a mapping"
                )
                _assert_exact_permissions(
                    override,
                    expected,
                    scope=f"{name}:{job_name}",
                )


def test_job_level_permission_widening_is_rejected() -> None:
    ci = deepcopy(_workflow("ci.yml"))
    ci["jobs"]["quality"]["permissions"] = {"contents": "write"}
    with pytest.raises(AssertionError, match="ci.yml:quality permissions"):
        _assert_exact_permissions(
            ci["jobs"]["quality"]["permissions"],
            {"contents": "read"},
            scope="ci.yml:quality",
        )

    audit = deepcopy(_workflow("prune-branches.yml"))
    audit["jobs"]["audit"]["permissions"] = {
        "contents": "read",
        "pull-requests": "write",
    }
    with pytest.raises(AssertionError, match="prune-branches.yml:audit permissions"):
        _assert_exact_permissions(
            audit["jobs"]["audit"]["permissions"],
            {"contents": "read", "pull-requests": "read"},
            scope="prune-branches.yml:audit",
        )


def test_workflow_parser_allows_explicit_override_of_yaml_merge_key() -> None:
    merged = """defaults: &defaults
  contents: read
permissions:
  <<: *defaults
  contents: write
"""
    document = _parse_workflow(merged, "merge-override.yml")
    assert document["permissions"] == {"contents": "write"}
