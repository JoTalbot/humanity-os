# Document ingestion: aggregate parent and parser-worker memory envelope

## Question

Does the parent-side reduction measured by R16 remain visible when parser workers
are included in the sampled process tree and the current Base64/TEXT persistence
allocation is retained?

This is a follow-up to the file-backed ingress probe, not a production benchmark.

## Source-grounded lifecycle

The current source snapshot (main at
\`2528e6996417b33ad5c6c6396b89a054d7b91097\`) has these relevant allocation
boundaries:

- \`POST /v1/documents/file\` accumulates request stream chunks and joins them
  before calling \`DocumentStore.create_binary()\` (R16 source audit).
- \`parse_document_isolated()\` writes the complete \`bytes\` input to a private
  temporary file and launches a bubblewrap worker.
- \`document_parser_worker.py\` opens \`/input/source\` and calls
  \`read(10 MiB + 1)\`, materializing the complete source in the child.
- \`DocumentStore.create_binary()\` persists
  \`base64.b64encode(data).decode("ascii")\` in the
  \`document_sources.source_bytes_base64\` TEXT column.

A file-backed ingress handoff can remove the ASGI parent's chunk-list + joined
source retention, but the current worker and persistence contract still
materialize complete source representations.

## Probe

Run on Linux:

\`\`\`sh
python -S benchmarks/probe_document_ingestion_process_tree.py
python -S benchmarks/probe_document_ingestion_process_tree.py --size-mib 10 --concurrency 4
\`\`\`

The stdlib-only probe runs each strategy in a fresh interpreter and starts one
child worker per concurrent request. Each worker reads its own source file,
verifies byte count and SHA-256, then holds the complete source bytes while the
parent creates the Base64 ASCII persistence representation. At a synchronized
sampling point it sums \`/proc/<pid>/smaps_rollup\` for the parent and all workers:
RSS, PSS, private and shared clean/dirty pages. It also verifies the parent
source bytes and expected Base64 lengths.

Compared strategies:

1. \`buffered-list-join\`: each request retains a list of 64 KiB chunk objects,
   a joined full source \`bytes\`, and the Base64 persistence value.
2. \`file-backed\`: each request streams chunks to its own temporary file, then
   reads the full source once for the unchanged Base64/TEXT persistence contract.

Both strategies create the same temporary source bytes and child-worker source
allocations. The only intended difference is parent-side retention of the
ingress chunk list.

## Synthetic measurements

Linux / Python 3.13.5, 10 MiB per request, concurrency 4, 64 KiB chunks.
Three independent runs produced the following aggregate PSS values:

| Strategy | Aggregate PSS (MiB) | Aggregate RSS (MiB) | Private dirty (MiB) |
|---|---:|---:|---:|
| Buffered list + join | 219.13 | 248.61–248.62 | 215.84–215.86 |
| File-backed ingress | 176.47–176.50 | 205.97–205.98 | 173.21–173.22 |
| Difference | about 42.65 | about 42.64 | about 42.64 |

All four workers in each run passed source length and SHA-256 checks; the parent
passed source integrity and Base64 length checks. Both strategies used 40 MiB
of temporary source files. The aggregate PSS difference is close to 4 × 10 MiB,
which is consistent with removing one retained chunk-list representation per
concurrent request in this deliberately simplified model.

These are synthetic, synchronized snapshots, not production capacity or latency
measurements. PSS is the primary aggregate metric; summing RSS counts shared
pages in each process and therefore overstates physical memory.

## Interpretation and limits

- The measured reduction is parent-side ingress retention, now observed together
  with N child processes. It does not show that the parser worker itself uses
  less memory.
- The child worker is a stdlib stand-in that reads and holds source bytes. The
  probe does not execute bubblewrap, pypdf, python-docx, Tesseract, OCR, FastAPI,
  Starlette, SQLite, WAL writes, extracted-text/chunk construction, or the real
  application route.
- The parent models the existing full-source Base64 persistence allocation, but
  not SQLite's internal page cache, transaction journal/WAL, or result materialization.
- The same synthetic repeated-byte source is used for every request. No
  representative PDF/DOCX entropy, parser expansion, request scheduling,
  cancellation, kernel page-cache accounting, cgroup limit, or multi-worker
  server topology is represented.
- Three repeat runs were stable for this fixture/runtime only. The result cannot
  be generalized to production p50/p95, throughput, capacity, or OOM risk.
- This was an equivalent local harness reproduction of the checked-in algorithm;
  the checked-in CLI itself, Ruff, pytest, packaging checks, and exact-head CI
  were not run in this connector-only batch.

## Design implication

R16's parent-only result is not erased when child workers are included: the
synthetic process-tree snapshot still shows roughly one source-size of parent
memory avoided per concurrent upload. However, the absolute process-tree memory
remains high because each parser worker reads the full source and the parent
retains a full source plus Base64 representation for persistence.

A production design would need separate, measured changes to the parser-worker
input protocol and source persistence contract. Any proposal must preserve the
10 MiB source cap, private temporary-file permissions, bubblewrap read-only
mount, digest/media-type validation, OCR opt-in, worker timeout and process-group
cleanup, atomic document/chunk/source/authorship writes, source-download
compatibility, and bounded temporary-disk admission/cleanup.

No production optimization is recommended from this synthetic result alone.
