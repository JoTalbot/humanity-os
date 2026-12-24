# OCR code-point CER and grapheme sensitivity

**Status:** research-only diagnostic; no production change recommended.

## Question

Does the current OCR evaluator's Unicode code-point CER materially misrepresent
visually perceived character errors for the project's documented English and
Ukrainian OCR scope?

## Current implementation

`src/humanity_os/ocr_evaluation.py` applies NFKC normalization, case folding,
and whitespace normalization, then computes Levenshtein distance over Python
string elements (Unicode code points). WER is computed over whitespace-split
tokens. This is a conventional CER/WER definition; it is not a defect by itself.

## Method

`benchmarks/probe_ocr_grapheme_metric_sensitivity.py` compares the current
code-point unit with extended grapheme clusters segmented by the optional
`regex` package's `\X` support. It reproduces the current text normalization
and uses small synthetic pairs:

- precomposed/decomposed Latin accented text;
- Ukrainian combining diaeresis versus the precomposed letter;
- an emoji skin-tone modifier;
- an emoji ZWJ sequence;
- a regional-indicator flag.

The optional `regex` package is used only to run this research probe. It is
not added to project dependencies and is not used by production code.

## Results (Python 3.13.5, regex 2026.5.9)

| Synthetic pair | Normalized equal | Code-point CER | Grapheme error rate |
|---|---:|---:|---:|
| `café` vs decomposed `cafe + ◌́` | yes | 0% | 0% |
| Ukrainian `і + ◌̈` vs `ї` | yes | 0% | 0% |
| `👍🏽` vs `👍` | no | 50% | 100% |
| `👩‍💻` vs `👩💻` | no | 33.33% | 200% |
| `🇺🇦` vs `🇺` | no | 50% | 100% |

Rates above 100% are possible for grapheme edit distance when one reference
cluster becomes multiple recognized clusters. That is one reason not to
silently substitute this metric for CER.

## Interpretation

1. NFKC collapses the tested canonical/compatibility representations for the
   Latin and Ukrainian examples, so the current normalization avoids false
   errors for these pairs.
2. Code-point and grapheme rates differ on emoji presentation sequences, but
   emoji are outside the documented OCR evaluation corpus requirements.
3. Grapheme error rate is a useful supplementary diagnostic for scripts and
   data where combining sequences or complex clusters are common. It is not
   directly comparable to standard CER release ceilings.
4. The synthetic cases do not establish real-world OCR accuracy, scanner
   behavior, or a production defect.

## Recommendation

Keep the production CER/WER contract unchanged. If the supported OCR language
scope expands to scripts where grapheme segmentation materially affects
readability, add a separately named grapheme metric with explicit UAX #29
versioning and representative human-transcribed corpus evidence. Do not
replace CER or alter existing release thresholds based on this probe.

## Reproduction

Install the optional research-only package in an isolated environment, then run:

```bash
python benchmarks/probe_ocr_grapheme_metric_sensitivity.py
```

No repository test suite, production code, dependencies, CI workflows, or
real/private OCR corpus were changed or exercised for this research.
