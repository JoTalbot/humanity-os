"""Tests for the research decision gate (``ops/research/check_research_decision.py``).

The research disposition record
(``docs/research/RESEARCH_DISPOSITION_2026-12-28.md``) requires every research
probe to carry an explicit ``implement`` or ``close`` decision. These tests
pin that the gate enforces the requirement for newly added research
artifacts, that it accepts the documented note format, and that it fails
closed when it cannot determine what a change adds.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

from ops.research.check_research_decision import (
    added_files,
    main,
    problems,
    recorded_decision,
)

REPOSITORY = Path(__file__).parents[1]
GATE = REPOSITORY / "ops" / "research" / "check_research_decision.py"
CI_WORKFLOW = REPOSITORY / ".github" / "workflows" / "ci.yml"


def _read(path: str) -> str:
    return "Decision: close"


def _git(repository: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", *arguments],
        capture_output=True,
        text=True,
        cwd=repository,
        check=True,
    )
    return completed.stdout.strip()


def _repository_with_note(tmp_path: Path, note: str) -> tuple[Path, str]:
    """Create a repository whose head commit adds one research note."""
    repository = tmp_path / "repo"
    (repository / "docs" / "research").mkdir(parents=True)
    _git(repository, "init", "-q")
    _git(repository, "config", "user.email", "gate@example.com")
    _git(repository, "config", "user.name", "gate")
    (repository / "docs" / "research" / "BASE.md").write_text(
        "Decision: close\n", encoding="utf-8"
    )
    _git(repository, "add", "-A")
    _git(repository, "commit", "-qm", "base")
    base = _git(repository, "rev-parse", "HEAD")
    (repository / "docs" / "research" / "NEW.md").write_text(note, encoding="utf-8")
    _git(repository, "add", "-A")
    _git(repository, "commit", "-qm", "new")
    return repository, base


def test_a_note_that_records_a_close_decision_passes() -> None:
    added = ["docs/research/SOME_PROBE.md"]
    assert problems(added, lambda path: "## Decision\n\nDecision: close\n") == []


def test_a_note_that_records_an_implement_decision_passes() -> None:
    added = ["docs/research/SOME_PROBE.md"]
    note = "**Decision:** implement\n"
    assert problems(added, lambda path: note) == []
    assert recorded_decision(note) == "implement"


def test_markdown_emphasis_does_not_hide_the_decision() -> None:
    for note, expected in (
        ("Decision: close", "close"),
        ("**Decision:** implement", "implement"),
        ("- Decision: close", "close"),
        ("__Decision__: implement", "implement"),
        ("Decision — close", "close"),
        ("decision: CLOSE", "close"),
    ):
        assert recorded_decision(note) == expected, note


def test_a_note_without_a_decision_fails() -> None:
    added = ["docs/research/SOME_PROBE.md"]
    found = problems(added, lambda path: "This is research-only.\n")
    assert len(found) == 1
    assert "does not record a decision" in found[0]
    assert "Decision: close" in found[0]


def test_a_probe_without_a_note_fails() -> None:
    added = ["research_prototypes/some_witness.py", "benchmarks/probe_some.py"]
    found = problems(added, _read)
    assert len(found) == 1
    assert "without a note that records the decision" in found[0]


def test_a_probe_with_a_decided_note_passes() -> None:
    added = [
        "docs/research/SOME_PROBE.md",
        "research_prototypes/some_witness.py",
        "benchmarks/probe_some.py",
    ]
    assert problems(added, _read) == []


def test_changes_that_are_not_research_are_not_gated() -> None:
    added = [
        "src/humanity_os/store.py",
        "tests/test_store.py",
        "docs/REPOSITORY_STATUS.md",
    ]
    assert problems(added, _read) == []


def test_only_added_files_are_inspected() -> None:
    assert problems([], _read) == []


def test_the_gate_fails_closed_when_the_changed_files_are_unknown() -> None:
    completed = subprocess.run(
        [sys.executable, str(GATE), "--base", "no-such-commit-ish"],
        capture_output=True,
        check=False,
        text=True,
        cwd=REPOSITORY,
    )
    assert completed.returncode == 1
    assert "could not determine the changed files" in completed.stderr


def test_the_gate_passes_for_a_change_without_research_artifacts() -> None:
    completed = subprocess.run(
        [sys.executable, str(GATE), "--base", "HEAD", "--head", "HEAD"],
        capture_output=True,
        check=False,
        text=True,
        cwd=REPOSITORY,
    )
    assert completed.returncode == 0, completed.stderr


def test_the_gate_fails_for_a_note_without_a_decision(tmp_path) -> None:
    repository, base = _repository_with_note(tmp_path, "research only\n")
    added = added_files(base, "HEAD", repository)
    assert added == ["docs/research/NEW.md"]
    completed = subprocess.run(
        [sys.executable, str(GATE), "--base", base, "--head", "HEAD"],
        capture_output=True,
        check=False,
        text=True,
        cwd=repository,
    )
    assert completed.returncode == 1
    assert "does not record a decision" in completed.stderr
    assert "Decision: close" in completed.stderr


def test_the_gate_passes_for_a_note_with_a_decision(tmp_path) -> None:
    repository, base = _repository_with_note(
        tmp_path, "## Decision\n\nDecision: close\n"
    )
    completed = subprocess.run(
        [sys.executable, str(GATE), "--base", base, "--head", "HEAD"],
        capture_output=True,
        check=False,
        text=True,
        cwd=repository,
    )
    assert completed.returncode == 0, completed.stderr


def test_the_gate_reports_a_probe_that_has_no_note(tmp_path) -> None:
    repository = tmp_path / "repo"
    (repository / "research_prototypes").mkdir(parents=True)
    _git(repository, "init", "-q")
    _git(repository, "config", "user.email", "gate@example.com")
    _git(repository, "config", "user.name", "gate")
    (repository / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(repository, "add", "-A")
    _git(repository, "commit", "-qm", "base")
    base = _git(repository, "rev-parse", "HEAD")
    (repository / "research_prototypes" / "witness.py").write_text(
        "print('probe')\n", encoding="utf-8"
    )
    _git(repository, "add", "-A")
    _git(repository, "commit", "-qm", "probe")
    completed = subprocess.run(
        [sys.executable, str(GATE), "--base", base, "--head", "HEAD"],
        capture_output=True,
        check=False,
        text=True,
        cwd=repository,
    )
    assert completed.returncode == 1
    assert "without a note that records the decision" in completed.stderr


def test_ci_runs_the_research_decision_gate() -> None:
    workflow = yaml.load(
        CI_WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    assert isinstance(workflow, dict)
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict)
    quality = jobs.get("quality")
    assert isinstance(quality, dict)
    steps = quality.get("steps")
    assert isinstance(steps, list)
    runs = [step.get("run", "") for step in steps if isinstance(step, dict)]
    assert any(
        "ops/research/check_research_decision.py" in run for run in runs
    ), "CI must run the research decision gate"


def test_main_fails_closed_outside_a_repository(tmp_path) -> None:
    """Without a repository the changed files are unknown, so the gate fails."""
    assert main(["--base", "HEAD", "--head", "HEAD", "--root", str(tmp_path)]) == 1
