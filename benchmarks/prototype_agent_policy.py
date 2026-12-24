"""Research-only prototype for a declarative, default-deny agent policy."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

RISK = {"read_only": 0, "pending_review_write": 1, "external_effect": 2}
TOP_KEYS = {"version", "default_effect", "profiles", "tools"}
PROFILE_KEYS = {
    "tools", "max_risk", "max_input_bytes", "max_output_bytes",
    "workspace_scope", "explicit_invocation_required",
}
TOOL_KEYS = {"risk", "approval_gate"}
APPROVAL_GATES = {"none", "before_invoke", "after_proposal"}


def validate_policy(policy: dict) -> None:
    if set(policy) != TOP_KEYS:
        raise ValueError("policy has missing or unknown top-level fields")
    if policy["version"] != 1 or policy["default_effect"] != "deny":
        raise ValueError("only policy version 1 with default_effect=deny is supported")
    if not isinstance(policy["profiles"], dict) or not isinstance(policy["tools"], dict):
        raise ValueError("profiles and tools must be objects")
    for name, profile in policy["profiles"].items():
        if (
            not isinstance(name, str) or not isinstance(profile, dict)
            or set(profile) != PROFILE_KEYS
        ):
            raise ValueError(f"invalid profile definition: {name!r}")
        if not isinstance(profile["tools"], list) or not all(
            isinstance(tool, str) for tool in profile["tools"]
        ):
            raise ValueError(f"profile {name!r} tools must be a string array")
        if profile["max_risk"] not in RISK:
            raise ValueError(f"profile {name!r} has unknown max_risk")
        for key in ("max_input_bytes", "max_output_bytes"):
            if type(profile[key]) is not int or profile[key] <= 0:
                raise ValueError(f"profile {name!r} {key} must be a positive integer")
        if profile["workspace_scope"] != "selected":
            raise ValueError("only explicit selected-workspace scope is supported")
        if profile["explicit_invocation_required"] is not True:
            raise ValueError("version 1 requires explicit invocation")
    for name, tool in policy["tools"].items():
        if not isinstance(name, str) or not isinstance(tool, dict) or set(tool) != TOOL_KEYS:
            raise ValueError(f"invalid tool definition: {name!r}")
        if tool["risk"] not in RISK or tool["approval_gate"] not in APPROVAL_GATES:
            raise ValueError(f"tool {name!r} has an unknown risk or approval gate")


def decide(policy: dict, *, profile_id: str, tool_name: str,
           explicit_invocation: bool, workspace_id: str | None,
           input_bytes: int, output_bytes: int = 0, approval_granted: bool = False) -> dict:
    validate_policy(policy)
    profile = policy["profiles"].get(profile_id)
    tool = policy["tools"].get(tool_name)
    reason = None
    obligations = []
    if profile is None:
        reason = "unknown_profile"
    elif tool is None:
        reason = "unknown_tool"
    elif tool_name not in profile["tools"]:
        reason = "tool_not_granted"
    elif profile["explicit_invocation_required"] and not explicit_invocation:
        reason = "explicit_invocation_required"
    elif profile["workspace_scope"] == "selected" and not workspace_id:
        reason = "workspace_scope_required"
    elif type(input_bytes) is not int or input_bytes < 0:
        reason = "invalid_input_size"
    elif input_bytes > profile["max_input_bytes"]:
        reason = "input_limit_exceeded"
    elif type(output_bytes) is not int or output_bytes < 0:
        reason = "invalid_output_size"
    elif output_bytes > profile["max_output_bytes"]:
        reason = "output_limit_exceeded"
    elif RISK[tool["risk"]] > RISK[profile["max_risk"]]:
        reason = "risk_ceiling_exceeded"
    elif tool["approval_gate"] == "before_invoke" and not approval_granted:
        reason = "approval_required"
    elif tool["approval_gate"] == "after_proposal":
        obligations.append("owner_review_required_before_activation")
    return {
        "effect": "deny" if reason else "permit",
        "reason_code": reason or "policy_permitted",
        "policy_version": policy["version"],
        "profile_id": profile_id,
        "tool_name": tool_name,
        "obligations": obligations,
    }


def self_check(policy: dict) -> dict:
    cases = [
        ("research_read", dict(profile_id="researcher", tool_name="documents.search",
            explicit_invocation=True, workspace_id="workspace:local-owner", input_bytes=128),
            "permit", "policy_permitted"),
        ("unlisted_shell", dict(profile_id="researcher", tool_name="shell.exec",
            explicit_invocation=True, workspace_id="workspace:local-owner", input_bytes=1),
            "deny", "unknown_tool"),
        ("implicit_call", dict(profile_id="researcher", tool_name="documents.search",
            explicit_invocation=False, workspace_id="workspace:local-owner", input_bytes=1),
            "deny", "explicit_invocation_required"),
        ("oversized_input", dict(profile_id="researcher", tool_name="documents.search",
            explicit_invocation=True, workspace_id="workspace:local-owner", input_bytes=20001),
            "deny", "input_limit_exceeded"),
        ("oversized_output", dict(profile_id="researcher", tool_name="documents.search",
            explicit_invocation=True, workspace_id="workspace:local-owner", input_bytes=1,
            output_bytes=20001), "deny", "output_limit_exceeded"),
        ("pending_memory", dict(profile_id="curator", tool_name="memory.propose",
            explicit_invocation=True, workspace_id="workspace:local-owner", input_bytes=512),
            "permit", "policy_permitted"),
        ("missing_workspace", dict(profile_id="researcher", tool_name="documents.search",
            explicit_invocation=True, workspace_id=None, input_bytes=1),
            "deny", "workspace_scope_required"),
    ]
    results = []
    for name, context, expected_effect, expected_reason in cases:
        actual = decide(policy, **context)
        passed = (actual["effect"], actual["reason_code"]) == (
            expected_effect, expected_reason
        )
        if name == "pending_memory":
            passed = passed and actual["obligations"] == [
                "owner_review_required_before_activation"
            ]
        results.append({"case": name, "passed": passed, "decision": actual})
    return {"cases": len(results), "passed": sum(r["passed"] for r in results),
            "failed": [r for r in results if not r["passed"]]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    policy = json.loads(args.policy.read_text(encoding="utf-8"))
    validate_policy(policy)
    if args.self_check:
        report = self_check(policy)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["passed"] == report["cases"] else 1
    print(json.dumps({"valid": True, "version": policy["version"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
