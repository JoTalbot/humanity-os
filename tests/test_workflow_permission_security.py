"""Least-privilege regressions for GitHub Actions workflow permissions."""

from copy import deepcopy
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
        },
        scope="release validation job",
    )
    _assert_exact_permissions(
        publish_permissions,
        {
            "actions": "read",
            "attestations": "read",
            "contents": "write",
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
    with pytest.raises(AssertionError, match="branch audit workflow permissions"):
        _assert_exact_permissions(
            _permissions(audit),
            {"contents": "read", "pull-requests": "read"},
            scope="branch audit workflow",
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
            },
            scope="release publication job",
        )
