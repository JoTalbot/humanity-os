"""Regression coverage for manual release tag identity."""

from pathlib import Path

import yaml


def test_manual_dispatch_rejects_existing_release_tag_before_validation() -> None:
    workflow_path = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"
    workflow = yaml.load(workflow_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    validate = workflow["jobs"]["validate"]
    validation_script = next(
        step["run"]
        for step in validate["steps"]
        if step.get("name") == "Validate release identity, license and main ancestry"
    )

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
