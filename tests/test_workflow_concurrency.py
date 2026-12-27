"""Regression guards for GitHub Actions workflow concurrency contracts."""

from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1] / ".github" / "workflows"


def _workflow(path: str) -> dict:
    """Parse workflow YAML with string keys, including the YAML 1.1 on key."""
    document = yaml.load((ROOT / path).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert isinstance(document, dict), f"{path} must be a YAML mapping"
    return document


def test_ci_concurrency_cancels_only_superseded_runs_for_the_same_pr_or_ref() -> None:
    concurrency = _workflow("ci.yml").get("concurrency")

    assert isinstance(concurrency, dict)
    group = concurrency.get("group", "")
    assert isinstance(group, str)
    assert "github.workflow" in group
    assert "github.event.pull_request.number" in group
    assert "github.ref" in group
    assert concurrency.get("cancel-in-progress") == "true"


def test_release_concurrency_queues_candidates_without_cancelling_publication() -> None:
    concurrency = _workflow("release.yml").get("concurrency")

    assert isinstance(concurrency, dict)
    group = concurrency.get("group", "")
    assert isinstance(group, str)
    assert "github.workflow" in group
    assert "inputs.version" in group
    assert "github.ref_name" in group
    assert concurrency.get("queue") == "max"
    assert concurrency.get("cancel-in-progress") != "true"
