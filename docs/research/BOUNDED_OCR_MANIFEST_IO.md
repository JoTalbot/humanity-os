# Bounded OCR Evaluation Input — Research Prototype

## Finding

The current `src/humanity_os/ocr_evaluation.py` checks the size of each text sample with `Path.stat()` and then calls `read_text()`. The JSON manifest itself is also read in full before its sample-count and per-sample character limits are checked. These are not hard input-byte bounds: a large manifest can be allocated before validation, and a sample file can grow after its metadata check but before its read.

## Prototype

`benchmarks/prototype_bounded_ocr_manifest_io.py` demonstrates bounded binary reads:

- Manifest input is capped at 1,000,000 bytes.
- Each reference/recognized file is capped at 100,000 bytes.
- The combined sample-file payload is capped at 2,000,000 bytes; the remaining aggregate budget is applied to the next read itself, not only checked afterward.
- Reads request at most limit + 1 bytes, so file growth after a metadata check cannot bypass the byte cap.
- The manifest directory is pinned by walking its absolute path component-by-component with `O_NOFOLLOW`; the manifest itself is then opened relative to that descriptor. Manifest and sample reads therefore share one directory identity.
- Manifest and sample files are opened with `O_NOFOLLOW | O_NONBLOCK` and checked with `fstat()` for regular-file type. This rejects symlinked manifests, symlinked roots, final/intermediate sample symlinks, and FIFO/device inputs without blocking.
- UTF-8 decoding, JSON shape, sample count, and path containment are validated before returning sample text. Deeply nested JSON recursion failures are converted to a controlled validation error.

This is a POSIX-oriented research prototype: it fails closed when directory-relative opens, `O_NOFOLLOW`, or `O_DIRECTORY` are unavailable. The manifest file itself is opened by its supplied path; the hardened descriptor walk applies to referenced sample files. Aggregate limits count bytes read, not Python object overhead or decoded string expansion.

## Regression matrix

The focused tests cover valid input, oversized manifest, oversized individual file, aggregate budget exhaustion during the read, path traversal, invalid UTF-8, final/intermediate symlink rejection (including manifest/root), and non-regular FIFO rejection without blocking. They validate the prototype contract, not production OCR security acceptance.

## Production decision gates

1. Decide whether the CLI's threat model includes untrusted local manifests or only owner-controlled files.
2. If input caps are adopted, enforce them during reads rather than relying on `stat()`.
3. Preserve the existing 100-sample and normalized-character limits; byte limits complement rather than replace semantic limits.
4. Define whether symlinks are allowed, whether concurrent filesystem mutation is in scope, and whether POSIX-only hardening is acceptable for supported platforms.
5. Run repository Ruff and exact-head CI before considering any production change.

## Scope

Research-only. No production source, schema, API, OCR parser, workflow, provider, or release behavior is changed. No real-world OCR corpus or accuracy claim is included.
