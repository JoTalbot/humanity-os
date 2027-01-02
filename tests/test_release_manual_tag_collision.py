"""Regression coverage for manual release tag identity."""

from pathlib import Path

import yaml


def _release_workflow() -> dict[str, object]:
    workflow_path = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"
    return yaml.load(workflow_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def _validation_script(workflow: dict[str, object]) -> str:
    jobs = workflow["jobs"]
    validate = jobs["validate"]
    return next(
        step["run"]
        for step in validate["steps"]
        if step.get("name") == "Validate release identity, license and main ancestry"
    )


def test_manual_dispatch_rejects_existing_release_tag_before_validation() -> None:
    validation_script = _validation_script(_release_workflow())

    collision_guard = (
        'if [ "$RELEASE_EVENT" = "workflow_dispatch" ] && '
        'git rev-parse --verify --quiet "refs/tags/$RELEASE_TAG" >/dev/null; then'
    )
    assert collision_guard in validation_script, (
        "manual dispatch must not reuse an existing tag that may point to a different commit"
    )
    assert "manual dispatch must not reuse an existing tag" in validation_script
    assert validation_script.index(collision_guard) < validation_script.index(
        'python ops/release/validate_version.py "$RELEASE_TAG"'
    )


def test_manual_tag_collision_guard_runs_after_fetching_remote_tags() -> None:
    validation_script = _validation_script(_release_workflow())

    fetch_tags = "git fetch --force --tags origin"
    collision_guard = 'git rev-parse --verify --quiet "refs/tags/$RELEASE_TAG"'
    assert fetch_tags in validation_script
    assert collision_guard in validation_script
    assert validation_script.index(fetch_tags) < validation_script.index(collision_guard)


def test_manual_tag_collision_guard_precedes_every_acceptance_and_publish_step() -> None:
    workflow = _release_workflow()
    validate = workflow["jobs"]["validate"]
    steps = validate["steps"]
    validation_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("name") == "Validate release identity, license and main ancestry"
    )
    acceptance_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("name") == "Require collaborative workspace acceptance before a 0.3 release"
    )
    build_script = next(
        step["run"]
        for step in steps
        if step.get("name") == "Build and verify distributions"
    )
    assert validation_index < acceptance_index
    assert steps[validation_index]["run"].index("manual dispatch must not reuse an existing tag") < (
        steps[validation_index]["run"].index(
            'python ops/release/validate_version.py "$RELEASE_TAG"'
        )
    )
    assert "python -m build" in build_script
    assert any(step.get("name") == "Generate signed provenance for release distributions" for step in steps)
    assert any(step.get("name") == "Upload validated release distributions" for step in steps)


def test_tag_push_keeps_tag_ancestry_validation_without_manual_collision_rejection() -> None:
    validation_script = _validation_script(_release_workflow())

    assert 'elif [ "$RELEASE_EVENT" = "push" ]; then' in validation_script
    assert 'test "$RELEASE_REF" = "refs/tags/$RELEASE_TAG"' in validation_script
    assert 'git rev-parse --verify "refs/tags/$RELEASE_TAG^{commit}"' in validation_script
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in validation_script
    assert validation_script.index('test "$RELEASE_REF" = "refs/tags/$RELEASE_TAG"') < (
        validation_script.index('git merge-base --is-ancestor "$GITHUB_SHA" origin/main')
    )
    assert "manual dispatch must not reuse an existing tag" in validation_script
