"""Regression guards for browser-audit npm installation in CI and Release."""

import re
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    ROOT / ".github" / "workflows" / "ci.yml",
    ROOT / ".github" / "workflows" / "release.yml",
)


def _npm_ci_commands(workflow_text: str) -> list[str]:
    """Return each npm ci invocation, including inline YAML and chained commands."""
    normalized = re.sub(r"\\\r?\n", " ", workflow_text)
    return re.findall(r"(?<![\w./-])npm\s+ci\b([^;&|\n]*)", normalized)


def _has_ignore_scripts_flag(command_args: str) -> bool:
    """Require the effective final boolean value to disable lifecycle scripts."""
    try:
        tokens = shlex.split(command_args, comments=True)
    except ValueError:
        return False

    # shlex does not execute Bash expansions. Reject substitutions, brace/glob,
    # tilde, process-substitution and redirection syntax conservatively.
    shell_expansion_markers = (
        "$", "`", "{", "}", "*", "?", "[", "]", "~", "<", ">", "(", ")", "\\"
    )
    if any(any(marker in token for marker in shell_expansion_markers) for token in tokens):
        # Static inspection cannot safely evaluate shell expansions that may add
        # a later --no-ignore-scripts argument at runtime. Brace expansion is
        # rejected conservatively even when shlex treats it as a literal token.
        return False

    enabled: bool | None = None
    false_values = {"false", "0", "no", "off"}
    true_values = {"true", "1", "yes", "on"}

    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            break
        if token == "--ignore-scripts":
            enabled = True
            if index + 1 < len(tokens) and tokens[index + 1].lower() in false_values:
                enabled = False
                index += 1
        elif token == "--no-ignore-scripts":
            enabled = False
        elif token.startswith("--ignore-scripts="):
            value = token.partition("=")[2].lower()
            enabled = value in true_values
        elif token.startswith("--no-ignore-scripts="):
            enabled = False
        index += 1

    return enabled is True


def test_npm_ci_guard_checks_each_chained_invocation() -> None:
    """A safe first command must not mask a later unsafe npm ci invocation."""
    commands = _npm_ci_commands("run: npm ci --ignore-scripts && npm ci")
    assert commands == [" --ignore-scripts ", ""]


def test_npm_ci_guard_finds_inline_yaml_run_commands() -> None:
    """Inline YAML run commands are subject to the same lifecycle-script guard."""
    assert _npm_ci_commands("      - run: npm ci") == [""]


def test_npm_ci_guard_rejects_false_and_negated_flag_overrides() -> None:
    """Substring matches must not accept explicit lifecycle-script re-enablement."""
    assert not _has_ignore_scripts_flag(" --ignore-scripts=false")
    assert not _has_ignore_scripts_flag(" --no-ignore-scripts")
    assert _has_ignore_scripts_flag(" --ignore-scripts ")


def test_npm_ci_guard_uses_last_effective_flag_value() -> None:
    """A later false override must not be masked by an earlier positive flag."""
    assert not _has_ignore_scripts_flag(" --ignore-scripts --ignore-scripts=false")
    assert not _has_ignore_scripts_flag(" --ignore-scripts --no-ignore-scripts")
    assert not _has_ignore_scripts_flag(" --ignore-scripts false")
    assert _has_ignore_scripts_flag(" --ignore-scripts=false --ignore-scripts")
    assert _has_ignore_scripts_flag(" --ignore-scripts=true")
    assert _has_ignore_scripts_flag(" --ignore-scripts -- --no-ignore-scripts")


def test_npm_ci_guard_ignores_shell_comments_and_quoted_comment_text() -> None:
    """A flag in a shell comment or quoted argument must not satisfy the guard."""
    assert not _has_ignore_scripts_flag(" # --ignore-scripts")
    assert not _has_ignore_scripts_flag(' " # --ignore-scripts"')
    assert _has_ignore_scripts_flag(" --ignore-scripts # --no-ignore-scripts")



def test_npm_ci_guard_checks_backslash_continued_commands() -> None:
    """A false override on a continued shell line must not be truncated."""
    continued = "run: npm ci --ignore-scripts " + chr(92) + chr(10) + "  --no-ignore-scripts"
    commands = _npm_ci_commands(continued)
    assert len(commands) == 1
    assert not _has_ignore_scripts_flag(commands[0])


def test_npm_ci_guard_rejects_dynamic_shell_arguments() -> None:
    """Runtime expansion could append an unsafe npm flag after the static guard."""
    assert not _has_ignore_scripts_flag(" --ignore-scripts $(printf '%s' --no-ignore-scripts)")
    assert not _has_ignore_scripts_flag(" --ignore-scripts ${NPM_EXTRA_FLAGS}")
    assert not _has_ignore_scripts_flag(" --ignore-scripts `printf '%s' --no-ignore-scripts`")
    assert not _has_ignore_scripts_flag(
        " --ignore-scripts {--ignore-scripts,--no-ignore-scripts}"
    )



def test_npm_ci_guard_rejects_glob_tilde_and_process_expansion() -> None:
    """Bash pathname, tilde and process expansion are outside the static grammar."""
    unsafe_arguments = (
        " --ignore-scripts *",
        " --ignore-scripts ?",
        " --ignore-scripts [ab]",
        " --ignore-scripts ~/extra-flags",
        " --ignore-scripts <(printf '%s' --no-ignore-scripts)",
        " --ignore-scripts >(cat)",
        " --ignore-scripts $((1 + 1))",
    )
    assert all(not _has_ignore_scripts_flag(arguments) for arguments in unsafe_arguments)


def test_browser_audit_npm_install_disables_lifecycle_scripts() -> None:
    """Keep dependency installation fail-closed against npm lifecycle hooks."""
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        commands = _npm_ci_commands(text)

        assert commands, f"{workflow.name} must install the locked npm graph with npm ci"
        assert all(_has_ignore_scripts_flag(command) for command in commands), (
            f"{workflow.name} must enable --ignore-scripts for every npm ci invocation"
        )
        assert "npm audit --audit-level=high" in text, (
            f"{workflow.name} must retain the high-severity dependency audit"
        )
        assert "npx playwright install --with-deps chromium" in text, (
            f"{workflow.name} must explicitly install Chromium for the browser audit"
        )
