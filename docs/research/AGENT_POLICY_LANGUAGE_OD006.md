# OD-006: agent policy language research and prototype

## Decision context

OD-006 is open and explicitly asks for a threat model and runtime prototype. The current runtime is deliberately narrow: `AGENT_PROFILES` hard-codes the researcher/curator tool lists; `TOOL_CATALOG` classifies risk and side effects; `AgentRuntime.invoke()` requires one explicit profile/tool pair and dispatches through fixed Python branches. Input and result serialization are capped at 20,000 UTF-8 bytes. The curator may create a `pending_review` memory proposal, while activation remains a separate owner action.

The question is whether the next policy representation should remain hard-coded, become declarative, or gain a general-purpose policy language.

## Approaches considered

| Approach | Strength | Cost / risk | Assessment |
|---|---|---|---|
| A. Keep Python allowlists | Small trusted computing base; straightforward review and type checking | Every policy edit requires code change/release; policy and dispatch metadata can drift | Safest near-term fallback; does not scale well to owner-configurable policy |
| B. Strict declarative JSON policy | Data-only, versioned, schema-checkable, reviewable diffs; no expression evaluator | Needs strict parser, immutable snapshots, policy/tool compatibility checks, and atomic reload semantics | **Recommended research direction** |
| C. Embedded expression DSL (CEL/Rego-like) | Flexible conditions and reusable rules | Adds parser/evaluator, complexity, policy-debugging burden, and new bypass/DoS surface; expressions can obscure effective grants | Premature for a local one-tool runtime |

Recommendation: investigate B, not a general-purpose language. Keep the policy vocabulary intentionally finite and non-executable. Do not allow user-authored predicates, Python callbacks, SQL fragments, shell snippets, regex evaluation, or network-resolved policy.

## Current architecture observations

- Profile-to-tool authorization is checked before argument validation and run creation.
- Tool implementations are selected by a fixed `if/elif` dispatch table; policy data must never create a new implementation or import path.
- The selected workspace and principal are propagated into document/knowledge/memory stores.
- Run ownership is guarded by a worker lease; side-effecting memory proposal creation and run completion share an owned SQLite transaction.
- Audit persistence stores digests and allowlisted event metadata, not raw tool arguments/results.
- The API remains behind the existing authentication boundary; non-owner `/v1/*` access remains fail-closed. This research does not propose changing that gate.

These properties mean a policy engine should be an authorization preflight around the existing fixed dispatcher, not a replacement for tool validation, store ACLs, leases, transaction boundaries, or OS isolation.

## Proposed version-1 policy contract

The throwaway prototype is in `benchmarks/prototype_agent_policy.py`, with an example at `benchmarks/agent_policy_v1.json`.

- Exact top-level fields: `version`, `default_effect`, `profiles`, `tools`.
- Only version 1 and `default_effect: deny` are accepted.
- Profile grants are explicit tool-name lists, with a maximum risk, byte budgets, selected-workspace requirement, and mandatory explicit invocation.
- Tool metadata carries a finite risk class and one of three approval gates: `none`, `before_invoke`, or `after_proposal`.
- Unknown fields, risk values, approval gates, profiles, tools, and unsupported scope modes are rejected or denied.
- The evaluator returns a decision and stable reason code; it does not execute tools.
- The `after_proposal` gate represents an obligation to obtain owner review before activation. It does not authorize automatic promotion of memory.

The prototype is deliberately incomplete: it does not load policy in the production runtime, persist approvals, authenticate policy authors, sign policy snapshots, implement hot reload, or bind the decision to a database transaction. It is an executable design probe, not production authorization code.

## Threat model and invariants

| Threat / failure | Required invariant |
|---|---|
| Unknown or misspelled tool/profile | Default deny; never infer a grant |
| Policy contains extra fields or unknown version | Reject the whole policy snapshot; do not partially apply it |
| Policy attempts to grant an unregistered tool | Deny; only the compiled tool catalog can dispatch |
| Risk metadata is weakened by policy | Runtime-owned tool risk is authoritative; policy may restrict, never lower, it |
| Missing/ambiguous workspace | Deny before run creation or tool side effects |
| Implicit/model-generated call | Deny unless a human explicitly submitted the invocation |
| Oversized arguments/results | Enforce existing byte limits independently of policy |
| Stale/revoked approval | Approval must be scoped to exact action, resource, workspace, principal, policy version, and expiry |
| Policy changes during a run | Pin immutable policy version/digest at run start and record it in audit metadata |
| Policy parser/evaluator failure | Fail closed; do not fall back to a permissive default |
| Memory proposal treated as durable memory | Keep pending proposal and owner activation as separate transitions |
| Cross-workspace/private-source access | Store-level workspace and authorship predicates remain mandatory regardless of policy permit |

Policy is not a sandbox. It cannot make an unsafe tool safe, isolate parser code, prevent a compromised process from reading host files, or replace network/loopback controls.

## Integration shape if the owner later approves implementation

1. Keep the tool implementation catalog in trusted code; add a startup compatibility check that every policy tool exists and every runtime tool has a risk classification.
2. Parse a complete policy snapshot at startup with strict versioned schema validation. Reject unknown keys and duplicate/ambiguous identifiers.
3. Compile to immutable in-memory structures. No arbitrary expressions, imports, or dynamic evaluation.
4. Evaluate authorization before creating a run. Include profile, tool, selected workspace, initiating principal, explicit invocation, input byte count, and effective risk.
5. Bind the decision to the run: record policy version/digest and a stable reason/obligation code, but never raw arguments.
6. Recheck authorization immediately before side effects. Keep the live lease and SQLite transaction as the final write gate.
7. Require approvals to be unforgeable, expiring, single-purpose records bound to the exact action. A pending-review proposal may be created without granting activation rights.
8. Add deny-by-default migration and rollback behavior; policy parse failure must not silently fall back to the old or broader grant set.
9. Test unknown fields/version, unknown tools, tool catalog drift, risk downgrade attempts, explicit invocation, workspace omission, stale approval, policy update during a run, lease loss, and denied-mutation state preservation.
10. Keep non-owner API access disabled until the separate workspace-isolation acceptance decision is completed.

## Prototype self-check

The checked-in prototype's eight cases are intended to cover: permitted researcher read, unknown shell tool denial, implicit invocation denial, oversized input denial, curator pending-memory proposal with an owner-review obligation, missing workspace denial, oversized output denial, and rejection of a truthy non-boolean invocation flag.

The prototype does not test concurrent policy updates, database-backed approval revocation, real runtime dispatch, or hostile process compromise.

## Conclusion

OD-006 should remain **Open**. Evidence supports a narrow declarative policy representation as the next prototype, but not yet a production policy language or a runtime migration. The safest boundary is: policy can subtract capabilities and require approvals; it cannot add executable tools, lower code-defined risk, bypass store authorization, or turn pending memory into approved memory.

## Evidence and limitations

- Static audit of `architecture/OPEN_DECISIONS.md`, `docs/AGENT_RUNTIME.md`, and `src/humanity_os/agent_runtime.py` on main snapshot `755aae97b98e2e255aa24067d5525b7155966f79`.
- The original seven-case prototype self-check passed 7/7 locally. An eighth truthy-non-boolean invocation regression was added in the follow-up commit but has not yet been executed locally; exact-head CI is pending.
- No production runtime, schema, API, auth/ACL, CI workflow, dependency, or test-suite changes.
- No full pytest/Ruff/package/CI run or production load benchmark is claimed.
- No policy activation, provider call, external side effect, merge, deployment, release, or publication performed.
