"""Regression guards for the CI workflow's least-privilege token contract."""

from pathlib import Path

import pytest
import yaml

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


class _UniqueKeyLoader(yaml.SafeLoader):
    """Reject ambiguous YAML mappings instead of accepting the last duplicate."""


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
                None, None, "unhashable mapping key", key_node.start_mark
            ) from error
        if key in explicit_keys:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate mapping key {key!r}", key_node.start_mark
            )
        explicit_keys.add(key)

    loader.flatten_mapping(node)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _has_least_privilege_permissions(workflow: str) -> bool:
    """Fail closed unless CI grants only contents: read at workflow scope."""
    try:
        document = yaml.load(workflow, Loader=_UniqueKeyLoader)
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
            "  contents: read\\n",
            "  contents: read\\n  id-token: write\\n",
            1,
        ),
        lambda text: text.replace(
            "  quality:\\n",
            "  quality:\\n    permissions:\\n      contents: write\\n",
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


@pytest.mark.parametrize(
    "workflow",
    [
        (
            "permissions:\\n"
            "  contents: write\\n"
            "  contents: read\\n"
            "jobs:\\n"
            "  quality:\\n"
            "    runs-on: ubuntu-latest\\n"
        ),
        (
            "permissions:\\n"
            "  contents: read\\n"
            "  contents: write\\n"
            "jobs:\\n"
            "  quality:\\n"
            "    runs-on: ubuntu-latest\\n"
        ),
        (
            "permissions:\\n"
            "  contents: read\\n"
            "jobs:\\n"
            "  quality:\\n"
            "    runs-on: ubuntu-latest\\n"
            "    permissions:\\n"
            "      contents: read\\n"
            "      contents: write\\n"
        ),
        (
            "permissions:\\n"
            "  contents: read\\n"
            "jobs:\\n"
            "  quality:\\n"
            "    runs-on: ubuntu-latest\\n"
            "  quality:\\n"
            "    runs-on: ubuntu-latest\\n"
        ),
    ],
    ids=(
        "duplicate-workflow-write-then-read",
        "duplicate-workflow-read-then-write",
        "duplicate-job-permission",
        "duplicate-job-identifier",
    ),
)
def test_ci_permission_guard_rejects_duplicate_yaml_keys(workflow: str) -> None:
    assert not _has_least_privilege_permissions(workflow)
