# Agent Policy Language: Architecture Spike

**Date:** 2026-12-23  
**Status:** research-only spike; no production policy engine proposed for immediate adoption  
**Source base:** `main` at `e006d1fc77c2de9f35ad41cd1cceee559c1b7dbd`

## Executive summary

The current Agent Runtime uses two static Python registries: `AGENT_PROFILES` grants each profile an explicit list of tool names, and `TOOL_CATALOG` describes each tool. `AgentRuntime.invoke()` rejects an unknown profile or a tool absent from that profile before argument validation, run creation, or dispatch. Dispatch is a fixed `if/elif` chain. This is a small, understandable, deny-by-default mechanism for the current two profiles and four tools.

Architecture decision OD-006 ("Agent policy language") remains open. The evidence requirement is a threat model and runtime prototype. This spike supplies a narrow policy-semantics prototype and a synthetic dispatch-cost benchmark. It does **not** justify replacing the current allowlists with a general-purpose policy language.

**Recommendation:** retain static allowlists while invocations remain explicit, one-tool, owner-initiated operations. If autonomous planning, delegated execution, or non-owner access is later enabled, first introduce a small versioned declarative policy format with exact-match subjects/resources, deny-overrides, default-deny, strict schema validation, and immutable precompiled indexes. Do not introduce a general expression language, wildcard matching, scripts, remote policy service, or dynamic attribute lookups in the first iteration.

## Source-grounded current state

Reviewed on the source base above:

- `src/humanity_os/agent_runtime.py` defines `AGENT_PROFILES` and `TOOL_CATALOG` as module-level Python dictionaries.
- The current profiles are `researcher` and `curator`. Their tool grants are exact string lists.
- `AgentRuntime.list_tools()` filters the static catalog using the profile's tool list.
- `AgentRuntime.invoke()` performs the exact profile/tool membership check before serializing arguments, creating a run, starting the lease heartbeat, or dispatching the tool.
- Tool dispatch is a fixed `if/elif` chain for the four registered tools. An unrecognized dispatch path raises `PermissionError`.
- Tool input schemas reject extra fields and constrain sizes. Run/event records store digests and allowlisted metadata rather than raw tool arguments/results.
- `memory.propose` is the only currently catalogued side-effecting tool. It creates a `pending_review` proposal; the curator cannot approve or activate durable memory. A user explicitly invokes one tool per request. The catalog's `requires_separate_approval` metadata must not be confused with a general policy decision point or an autonomous approval workflow.
- `docs/FAIL_CLOSED_SECURITY.md` documents a separate HTTP authorization boundary, including the non-owner `/v1/*` deny gate. Agent tool allowlists do not replace route middleware, workspace scoping, store authorization, or resource authorship checks.
- `docs/AGENT_RUNTIME.md` explicitly says the runtime has no model-driven planner, autonomous loop, background scheduler, or multi-step tool chain.

The current static approach is therefore proportionate to the supported execution model. The key architectural limitation is not its performance; it is that grants, tool metadata, and dispatch registration are represented in code rather than as a separately versioned policy artifact.

## Threat model and failure modes

| Failure mode | Why a policy language could make it worse | Required control before adoption |
|---|---|---|
| Missing or malformed policy | Parser fallback can accidentally widen access | Missing, malformed, unsupported-version, or partially loaded policy must deny all protected actions |
| Unknown subject/tool/resource | Wildcards or permissive defaults can turn typos into grants | Exact identifiers; unknown values deny; no implicit wildcard |
| Conflicting rules | First-match order can make behavior depend on file ordering | Explicit deny-overrides semantics, independent of rule order |
| Policy drift from dispatch | A policy may allow a tool that is not registered, or metadata may disagree with implementation | Validate every referenced tool against the runtime registry at load time; unknown tool makes policy invalid |
| Stale policy after revocation | Long-lived workers may continue using an old compiled grant | Immutable policy snapshots with revision/digest; explicit reload boundary; revocation must invalidate every worker before any broader deployment |
| Context spoofing | Caller-controlled principal/workspace/risk fields can manufacture a grant | Decision context must come from authenticated middleware and trusted server-side resource resolution, never tool arguments |
| Approval confusion | "Allowed to invoke" may be mistaken for "approved to commit a consequential action" | Model invocation permission and separate human approval as distinct decisions and audit events |
| Overly broad ABAC/DSL | Expressions, nested conditions, and custom functions enlarge parser and review surface | No user-supplied expressions or executable code; begin with a deliberately small schema |
| Policy logging leaks data | Full decision inputs can contain private resource identifiers or content | Audit policy ID/revision, decision, reason code and action identifiers only; never raw arguments or prompt content |

The policy engine must remain one layer in a defense-in-depth chain. A positive tool decision cannot bypass network, authentication, CSRF, workspace, capability, resource visibility, or store-level checks.

## Prototype semantics

`benchmarks/probe_agent_policy_language.py` is a dependency-free synthetic spike. It compares:

1. The current-style per-profile set membership check.
2. A linear scan over exact-match allow/deny rules.
3. A precompiled exact-match dictionary index.

The prototype defines these semantics:

- no matching allow means deny;
- unknown agent and unknown tool deny;
- subject and tool matching are exact;
- any matching deny overrides matching allows;
- invalid effects are rejected;
- compiled index preserves deny-overrides.

It intentionally does not model wildcard, hierarchy, attribute expressions, time windows, resource conditions, policy distribution, approval workflows, or concurrency. It is not imported by production code.

## Synthetic benchmark

Environment: Python 3.13.5, Linux x86_64, glibc 2.41.

Workload: 16 synthetic agents × 16 tools, 257 exact-match rules including one conflicting deny, one allowed decision near the end of the scan, 7 repeats × 20,000 decisions per method (140,000 decisions per method). The index build took 29,274 ns in this run.

| Evaluator | Median batch-average ns/decision | P95 batch-average ns/decision | Relative median |
|---|---:|---:|---:|
| Static allowlist | 282.1 | 500.4 | 1.00× |
| Linear rule scan | 8,173.7 | 9,685.9 | 28.97× |
| Compiled exact index | 242.8 | 303.4 | 0.86× |

Seven semantic assertions passed: exact allow, default deny, unknown agent deny, unknown tool deny, deny-overrides, exact subject scoping, and compiled-index deny-overrides.

**Interpretation limits:** these are synthetic interpreter-level timings, not an application load test or a statistically controlled performance claim. P95 is the 95th percentile of seven per-batch averages, not individual request latency. The compiled index's apparent small advantage over static membership is not meaningful evidence that a policy engine is faster. The only robust qualitative result is that a naive linear scan scales with the number of rules, while a precompiled exact-key index avoids that scan. Database access, HTTP middleware, policy reload, multi-process distribution, and concurrency are not measured.

## Proposed adoption boundary

Do not add a policy DSL for the current two-profile/four-tool owner-only runtime. Static allowlists remain simpler to audit and have lower operational risk.

Revisit only when at least one of these becomes a committed requirement:

- model-generated or multi-step plans select tools without a separate owner request for every invocation;
- non-owner principals receive agent tool access;
- grants become tenant-, resource-, or time-scoped;
- operators need auditable policy changes independent of code releases.

If triggered, prototype a versioned JSON subset with:

- exact `agent_id`, `tool_name`, and optional server-derived `workspace_id` / principal scope;
- `allow` and `deny` effects only;
- default deny and deny-overrides;
- strict unknown-field rejection and full validation before activation;
- compile-on-load to an immutable exact-match index;
- explicit policy revision and SHA-256 digest in decision audit;
- atomic snapshot swap, never partial in-place mutation;
- no wildcard, arbitrary expression, script, remote PDP, or caller-supplied context in v1.

A policy decision should return a stable reason code (for example, `policy_missing`, `subject_unknown`, `tool_unknown`, `explicit_deny`, `no_matching_allow`, `allow`). Do not return policy internals or private resource data to an untrusted caller.

## Required gates before any production implementation

1. Define the threat model and trusted source of each decision-context field.
2. Specify whether approval is required at invocation, at side-effect commit, or both; keep durable-memory approval separate.
3. Prove missing/invalid policy, unknown identifiers, stale revisions, and conflicting rules fail closed.
4. Add negative tests asserting no run, event, proposal, or other side effect is created on denied decisions.
5. Test revocation across every worker/process and define a bounded propagation guarantee.
6. Verify that route middleware, non-owner gate, workspace scoping, authorship visibility, and store checks remain independently enforced.
7. Benchmark representative policy sizes and concurrent decision throughput in the actual runtime before choosing a more complex evaluator.
8. Document rollback: invalid policy must leave the prior known-good policy active only if its revision is explicitly pinned and not revoked; otherwise fail closed. Never silently fall back to a permissive default.

## Conclusion

OD-006 is not a reason to build a DSL immediately. The current static mechanism is appropriate for the current explicit, owner-driven, one-tool runtime. The spike demonstrates the main performance pitfall of a naive rule interpreter and a low-cost exact-key compilation option for a future constrained policy format. The next meaningful step is to define the future authorization/approval model when autonomous or collaborative execution is actually in scope, not to add speculative policy complexity now.
