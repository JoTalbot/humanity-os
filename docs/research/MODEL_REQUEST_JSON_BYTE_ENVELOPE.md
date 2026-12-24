# Character limits are not request-byte limits

## Question

Do the character limits on model request fields also bound the UTF-8 or JSON
request-body size tightly enough to serve as a byte-budget guarantee?

## Source audit

On the inspected `main` HEAD `d4853b77eae68a67c07cd6016b0ba01f2af51dcd`:

- `ModelGenerationRequest.prompt` permits up to 20,000 Python string
  characters.
- `ModelGenerationRequest.system_instruction` permits up to 4,000
  characters.
- `AnswerContextRequest.max_context_chars` and the answer-context response
  count Python string characters, not serialized bytes.
- The model gateway contract delegates provider-specific limits to the
  injected adapter; no tokenizer or request-byte accounting appears in the
  inspected gateway contract.

Python `len(str)` counts Unicode code points. UTF-8 uses a variable number of
bytes per code point. JSON serializers may additionally escape non-ASCII
characters, quotes, backslashes, and control characters. Thus a character
limit alone is not a request-byte limit and is not a model-token limit.

## Probe

Run:

```sh
python benchmarks/probe_model_request_json_byte_envelope.py
```

The stdlib-only probe constructs a maximum-sized prompt (20,000 code points)
and system instruction (4,000 code points) for ASCII, Cyrillic, CJK, emoji,
and a JSON-escaped control-character profile. It compares raw UTF-8 field
bytes with compact UTF-8 JSON and ASCII-escaped JSON serialization.

Observed with Python 3.13:

| Profile | Field characters | Raw UTF-8 field bytes | Compact UTF-8 JSON bytes | ASCII-escaped JSON bytes |
|---|---:|---:|---:|---:|
| ASCII | 24,000 | 24,000 | 24,037 | 24,037 |
| Cyrillic | 24,000 | 48,000 | 48,037 | 144,037 |
| CJK | 24,000 | 72,000 | 72,037 | 144,037 |
| Emoji | 24,000 | 96,000 | 96,037 | 288,037 |
| JSON control | 24,000 | 24,000 | 144,037 | 144,037 |

The control-character case is an adversarial serialization boundary, not a
claim that normal document ingestion preserves or routinely emits such text.
The exact sizes include a small fixed JSON envelope for the two fields.

## Interpretation

- The same 24,000 accepted field characters produced 24,037 to 288,037 JSON
  bytes in this probe, depending on content and serializer policy.
- Compact UTF-8 serialization still varies by content: emoji required four
  bytes per code point, versus one for ASCII.
- ASCII-escaped JSON can expand Cyrillic/CJK to six bytes per code point and
  supplementary-plane emoji to twelve bytes per code point.
- These measurements concern serialized bytes only. They do not measure
  tokenizer output, provider-side framing, HTTP compression, ASGI buffering,
  RSS, latency, or production request distributions.

## Recommendation

Keep character limits for schema-level input validation, but do not describe
them as request-body byte limits or model token budgets. If a strict inbound
memory/transport envelope is required, enforce a raw request-body byte cap
before JSON parsing, with explicit treatment of compressed bodies. Provider
adapters should separately enforce provider-specific token/context limits
using their actual tokenizer or authoritative provider usage metadata.

A production change should be a separate task with tests proving the byte cap
runs before full body materialization and does not weaken existing fail-closed
authentication or request handling. No production change is proposed here.
