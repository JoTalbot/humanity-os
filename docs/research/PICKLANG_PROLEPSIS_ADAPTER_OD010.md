# OD-010: PICKLANG / PROLEPSIS adapter boundary research

**Status: research only. No integration or execution authority is granted.**

## Executive finding

HUMANITY OS, PICKLANG and PROLEPSIS solve adjacent but different problems:

- HUMANITY OS owns identity, workspace selection, resource ACLs, approval policy, and the bounded local Agent Runtime.
- PICKLANG provides a compact agent/workflow language, tool contracts, result projection, budgets, and a durable execution layer.
- PROLEPSIS/WEAVE provides a canonical IR, event-sourced execution history, CAS artifacts, deterministic replay, and conformance-oriented runtime semantics.

The safe integration seam is a **data-only execution envelope**, not shared authority and not a direct runtime/plugin import. A producer may describe a completed execution and reference immutable artifacts. HUMANITY OS must independently resolve the principal/workspace, evaluate its own tool catalog and ACLs, and decide whether any follow-on action is permitted.

## Repository audit snapshot

Inspected the default-branch READMEs and integration contract of `JoTalbot/picklang`, the WEAVE overview in `JoTalbot/prolepsis`, and HUMANITY OS's `AGENT_RUNTIME_CONTRACT.md` and `agent_runtime.py`.

| Concern | HUMANITY OS | PICKLANG | PROLEPSIS / WEAVE |
|---|---|---|---|
| Primary role | Local knowledge + bounded agent host | Compact orchestration language + durable runner | Canonical IR + deterministic execution fabric |
| Execution model | Fixed Python dispatch by profile/tool | PICK IR interpreter / durable activity runner | Canonical IR reducer/frontier and runtime |
| Tool boundary | Fixed `TOOL_CATALOG`, Pydantic input models | Function/MCP adapters and contracts | Declared capabilities and runtime bindings |
| Persistence | SQLite domain stores and append-only run events | CAS + durable activity journal; optional Temporal | CAS Beam + ordered Pick log |
| Replay | Run metadata/event history; tool result digest | Durable resume and activity results | Canonical state digest from IR + ordered log |
| Authority | Principal/workspace ACL + approval gate | Program capabilities and adapter contracts | Runtime capability declarations / execution policy |

Important boundary: PICKLANG's local tool-contract wrapper validates arguments/results but does not roll back effects inside an already-called adapter. A WEAVE capability declaration is not a HUMANITY OS principal or workspace grant. Neither system's replay proof is, by itself, proof that a HUMANITY OS action was authorized.

## Proposed adapter contract (v0.1)

The prototype in `benchmarks/prototype_execution_envelope.py` accepts only:

1. Protocol version and producer identity (`picklang` or `prolepsis`).
2. Execution ID and terminal status.
3. Explicit task, workspace and principal *claims*.
4. A duplicate-free list of requested tool identifiers.
5. A bounded summary and content-addressed artifact metadata.
6. A SHA-256 digest over canonical JSON payload bytes.

It returns a metadata projection with `authorization=NOT_EVALUATED` and `dispatch=NOT_PERFORMED`.

### Hard invariants

- Unknown fields, protocol versions, producers, tools and malformed digests are rejected.
- Only the three current read-only HUMANITY OS tool IDs are admitted by this research prototype: `knowledge.search`, `documents.search`, `documents.context`.
- `memory.propose` and every future write/external-effect tool are rejected, not merely marked as allowed.
- Booleans are not accepted as integer artifact sizes; duplicate tool IDs are rejected.
- Artifact count and aggregate bytes are bounded.
- A payload digest detects accidental mismatch, **not forgery**. It is not a signature, identity assertion or authorization token.
- Workspace/principal fields are untrusted claims. The receiving service must derive identity from its authenticated request context and compare claims; it must never trust the envelope to select another workspace.
- No source code, PICK text, WEAVE IR, executable expression, shell command, MCP endpoint, secret, or arbitrary callback is accepted by the prototype.
- Validation does not execute, authorize, persist, schedule, or dispatch anything.

## Research prototype evidence

Python 3.13, standard library only:

- Isolated Python harness of the validator contract: 6/6 checks passed (one positive plus five negative cases). The checked-in CLI file itself was not executed in this connector-only batch.
- Negative cases: write-capability request, duplicate tool, boolean-as-integer size, post-digest tampering, unknown producer.
- Isolated Python harness microbenchmark: 5,000 iterations × 7 repeats. Observed p50 18.8 µs/envelope, with individual repeat values 16.2–35.6 µs in this session. The checked-in CLI was not benchmarked.

These figures describe only an in-process Python metadata validator. They exclude IPC, authentication, SQLite, CAS reads/writes, runtime startup, scheduling, network, serialization of artifact bodies, and production concurrency. They are not a throughput or latency forecast.

## Recommended integration sequence

1. **Offline conformance first:** shared JSON test vectors, canonicalization rules, strict unknown-field rejection, and cross-language digest parity.
2. **Read-only adapter next:** HUMANITY OS supplies a bounded, ACL-filtered context packet to an external runtime; the response returns only artifact references and evidence metadata.
3. **Re-authorize at the host:** derive principal/workspace from the authenticated host context, check current ACLs and current tool catalog, and reject stale or mismatched claims.
4. **Approval remains host-owned:** any write or external side effect must return as a proposal. HUMANITY OS creates its own pending approval object; external runtimes cannot approve it or activate memory.
5. **Idempotency and reconciliation:** bind any future side-effect proposal to a host-generated idempotency key and reconcile ambiguous timeouts before retry.
6. **Only then consider durable execution:** map PICK/WEAVE replay metadata to HUMANITY OS audit references without treating external replay as a substitute for host-side authorization or audit.

## Explicit non-goals

- No dependency on PICKLANG, PROLEPSIS, Temporal, MCP, or network services is added to HUMANITY OS.
- No external runtime is enabled by default.
- No collaborator access, remote hosting, provider traffic, shell access, or external action is enabled.
- No claim is made that the prototype is a sandbox, signature system, trust boundary, or production-ready adapter.
- OD-010 remains **Open** pending cross-repository conformance vectors, authenticated identity binding, threat-model review, failure/replay tests, and owner policy decision.

## Reproduction

```bash
python benchmarks/prototype_execution_envelope.py --self-test
python benchmarks/prototype_execution_envelope.py --benchmark
```


## Follow-up hardening — 2026-12-24

The validator now rejects a requested-tool list longer than the complete read-only catalog before constructing the duplicate-detection set. This bounds the list cardinality at three, rather than relying only on the allowlist subset check (which would otherwise accept an arbitrarily long duplicate list only to reject it later). A dedicated negative self-test covers four requested entries. The checked-in self-test was added but has not been executed in this connector-only batch; the earlier isolated harness result remains 6/6 and does not include this new case. Exact-head CI must validate the updated source; CI does not execute the research self-test unless explicitly wired to do so.


## Raw JSON parser hardening — 2026-12-24

The CLI now reads input as bytes and passes it through `parse_envelope_json()` before envelope validation. This closes the parser-ambiguity gap that exists when a JSON parser silently collapses duplicate keys before the validator sees a mapping.

The research parser now:
- decodes UTF-8 strictly;
- rejects duplicate keys at every object depth using `object_pairs_hook`;
- rejects NaN and Infinity through `parse_constant`;
- rejects escaped lone surrogates before projection;
- rejects non-object roots and malformed JSON;
- bounds the raw envelope to 256 KiB before parsing and converts excessive nesting into a fail-closed parse error.

The checked-in self-test includes raw-byte cases for a valid canonical envelope, nested duplicate keys, non-finite numbers, a lone surrogate, invalid UTF-8, a non-object root, and an oversized payload. The expanded self-test has **not** been executed in this connector-only batch; no new PASS is claimed. The existing repository CI is not known to invoke this standalone research CLI. A future acceptance step must execute the checked-in self-test and add cross-language raw-byte vectors; this parser remains a Python-only research implementation, not a production protocol.
