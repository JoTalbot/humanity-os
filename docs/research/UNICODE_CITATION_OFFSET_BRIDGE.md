# Research: Unicode citation offset bridge

**Status:** research-only prototype. No production citation, API, storage, or browser behavior is changed.

## Problem

The source and chunk offset contract currently uses Python string offsets. Python indexes Unicode code points, while JavaScript string indexing and `String.slice()` use UTF-16 code units. These coordinate systems agree for basic multilingual-plane characters but diverge after astral characters such as many emoji. A future UI selection/highlighting feature that applies backend offsets directly to JavaScript string APIs could select the wrong substring after the first astral character. Static inspection of the current browser viewer found that it renders chunk text as text and uses `Array.from()` for one code-point length check; no current offset-based text-selection defect was confirmed.

For example, in `A😀Б`, the Python range for `Б` is `[2, 3)`; the corresponding JavaScript UTF-16 range is `[3, 4)`.

## Prototype contract

`benchmarks/prototype_unicode_offset_bridge.py` provides:

- Python code-point boundary to UTF-16 code-unit boundary conversion.
- UTF-16 boundary to Python conversion.
- Half-open range conversion in both directions.
- Type/range validation, including rejection of UTF-16 offsets that split a surrogate pair or source strings containing unpaired surrogate code points.

The mapping deliberately does not use grapheme clusters. Combining marks and zero-width-joiner sequences contain multiple code points/code units even when rendered as one visible symbol. UI selection/highlighting must use the same coordinate system as the string API being called.

## Regression coverage

`tests/test_unicode_offset_bridge_probe.py` covers BMP Cyrillic, astral emoji, combining marks, a ZWJ family sequence, round-trip range conversion, surrogate-pair interior rejection, booleans, and out-of-range values.

## Adoption constraints

- Keep persisted and API offsets in the existing Python code-point coordinate system unless a versioned contract change is explicitly approved.
- Convert only at the browser boundary, using the exact same source string revision whose digest and offsets were verified by the server.
- Do not normalize Unicode, line endings, whitespace, or extracted text between offset production and highlighting. NFC/NFD normalization or CRLF rewriting changes offsets.
- Reject a browser offset that lands inside a surrogate pair; silently rounding could select a different source range.
- This prototype does not validate parser locator correctness, grapheme-aware visual selection, semantic citation support, source authenticity, or ACL/workspace authorization.
- Production adoption requires browser regression coverage against real source strings containing astral symbols, combining marks, ZWJ sequences, and mixed newlines, plus exact-source revision checks.

## Validation status

The helper is pure research code and has no production imports. Repository pytest/Ruff, browser automation, and real PDF/DOCX parser integration were not run in this batch. No runtime or provider traffic is involved.
