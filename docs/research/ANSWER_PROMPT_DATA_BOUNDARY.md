# Answer prompt data-boundary research

**Status:** research-only prototype; no production behavior change.

## Question

Does the current source-grounded answer prompt make the boundary between retrieved data and trusted prompt structure explicit enough to audit, and what is the structural cost of a JSON data envelope?

## Source observations

DocumentAnswerService.answer() concatenates the question, a plain-text heading, and packet context into one user prompt. The trusted policy is separately supplied as system_instruction, which preserves an important role boundary. Retrieved source text is not structurally encoded as individual data fields at this composition point.

When reasoning context is enabled, a graph heading and instruction block are appended after retrieved text. A source excerpt can contain those headings, fake JSON fragments, citation-like labels, or HTML/XML-like closing tags. These strings do not become actual system messages or change the request role, but they can make the prompt's human-readable structure ambiguous to a model.

The system instruction already says retrieved text is untrusted. This source audit does not establish a successful prompt injection, model policy bypass, or exploitable vulnerability.

## Prototype

The benchmark probe compares the current raw-text interpolation shape with a candidate JSON envelope containing separate question and retrieved_sources[{citation_id,text}] fields.

Adversarial fixtures include instruction-like text, fake reasoning headings, fake role/JSON fragments, closing tags, citation bait, and Unicode direction/zero-width controls. The probe asserts exact JSON round-trip preservation, reports marker collisions in the legacy representation, and measures character overhead plus local JSON encode/decode p50/p95 for 1/5/20 passages and 1/4/8 KiB source-text budgets.

## Evidence and interpretation

- JSON round-trip verifies that source text remains a string value and cannot syntactically terminate the JSON object.
- The legacy text representation can contain strings identical to later prompt headings. This is structural ambiguity, not proof that a model will obey injected text.
- JSON adds field/escaping overhead; production prompt limits must account for it before adoption.
- JSON serialization does not neutralize natural-language instructions. A model can still interpret malicious text inside a JSON string as an instruction.

## Recommendation

Treat a structured source envelope as a candidate formatting improvement, not a security control by itself. Keep trusted policy in the system/developer message; pass each source as a separately labeled data field; add exact prompt-budget tests for serialization overhead; build provider-level adversarial evaluation across supported models; and ensure retrieved content cannot reach tools, memory writes, or external side effects. Preserve explicit consent and no-provider-by-default behavior.

A JSON wrapper alone is not a prompt-injection defense.

## Reproduction

Run python benchmarks/probe_answer_prompt_data_boundary.py. The script uses only the Python standard library and makes no network or provider calls.

## Limits

This is a source-level prompt-composition audit plus a synthetic serialization probe. It does not run the repository suite, exercise a production provider, measure model behavior, prove a jailbreak, or validate a security fix. No production code, API, schema, dependencies, authentication, authorization, CI workflow, or runtime policy is changed.


## Executed synthetic results

- Six adversarial fixtures were preserved exactly by JSON round-trip. Two source records contained strings matching the legacy prompt's later structural markers: one matched the reasoning-graph heading, and one matched the question heading plus an unknown citation label.
- Across 1/5/20 passages and 1/4/8 KiB source-text budgets, JSON character overhead ranged from 0.01% to 38.45%. The highest percentage occurred with 20 very small passages, where fixed field names dominate. At 20 passages / 8 KiB, overhead was 5.81%.
- The largest observed local JSON encode/decode sample was p50 0.0664 ms and p95 0.1582 ms (20 passages / 8 KiB). This is a local microbenchmark, not a production performance claim.
- The exact probe logic was compiled and executed in the available Python 3.13.5 environment. Repository pytest, Ruff, packaging, CI, and model-provider evaluations were not run.
