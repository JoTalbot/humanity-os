# OCR evaluation protocol

The current OCR integration test uses a generated scanned-PDF fixture. That proves the isolated OCR path executes; it does **not** prove accuracy on real scanners, phone cameras, skewed pages, faint print, tables, or mixed-language documents.

This protocol and the `humanity-os-ocr-eval` utility make real-world accuracy measurable without sending source material to an external service.

## Build a private evaluation corpus

For every page, keep two UTF-8 text files:

- `reference_file`: a human-checked transcription of the page.
- `recognized_file`: the text produced by HUMANITY OS OCR for the same page.

Use representative, non-sensitive samples across English and Ukrainian: clean printed pages, phone-camera perspective/skew, low contrast, small fonts, multi-column layouts, tables, and mixed-language pages. Exclude handwriting unless handwriting is an explicit product requirement. Record scanner/device class and scan conditions separately in your private evaluation notes.

Keep the corpus private. The evaluator prints metrics only and does not include source text in its output.

## Manifest format

Create a directory containing a manifest and page-level text files:

```text
ocr-corpus/
  manifest.json
  reference/
    en-clean-01.txt
    uk-clean-01.txt
  recognized/
    en-clean-01.txt
    uk-clean-01.txt
```

Example `manifest.json`:

```json
{
  "samples": [
    {
      "language": "en",
      "reference_file": "reference/en-clean-01.txt",
      "recognized_file": "recognized/en-clean-01.txt"
    },
    {
      "language": "uk",
      "reference_file": "reference/uk-clean-01.txt",
      "recognized_file": "recognized/uk-clean-01.txt"
    }
  ]
}
```

Run the local evaluator:

```bash
humanity-os-ocr-eval ./ocr-corpus/manifest.json
```

The output reports character error rate (CER) and word error rate (WER), overall and by language. Text comparison uses Unicode NFKC normalization, case folding, and whitespace normalization. Punctuation and language-specific letters are retained. File paths must resolve inside the manifest directory; evaluation is bounded to 100 pages, 3,000 normalized characters per page, and 20,000 normalized characters across the corpus to keep CPU and memory use predictable.

## Proposed release evaluation gates

These are initial engineering targets, not claims about current accuracy. They must be measured on a representative, human-transcribed corpus before OCR quality can be called validated.

| Corpus segment | Proposed CER ceiling | Proposed WER ceiling |
|---|---:|---:|
| Clean printed English | 5% | 15% |
| Clean printed Ukrainian | 5% | 15% |
| Degraded camera/scanner pages | 10% | 25% |

Also manually verify all dates, monetary values, identifiers, names, and other critical fields in the sample set. CER/WER alone do not guarantee that a short but important value is correct.

Record corpus size, languages, device/scanner conditions, sample exclusions, per-language metrics, worst pages, and critical-field errors. Keep the raw corpus and detailed report outside public CI unless the owner explicitly approves publication and confirms that the samples contain no private or licensed material.

## Current status

- Automated generated-fixture OCR integration: covered by CI, including a CER/WER threshold assertion for the generated English scan.
- Repeatable CER/WER evaluator: implemented and tested.
- Representative real-world scan corpus: not supplied or validated yet.
- OCR confidence calibration: not implemented. Tesseract confidence remains a heuristic signal, not a probability or factual verification.
