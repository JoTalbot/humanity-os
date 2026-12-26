# Outbox receipt enumeration completeness

## Research question

The receipt-equivocation probe scans every receipt row visible in its local SQLite table. A real provider adapter may instead expose a paginated receipt/event lookup. Can the sender safely reconcile after reading only some pages, or after pages were assembled from different provider snapshots?

## Finding

A receipt set is usable only after a provider-authenticated terminal page proves completion for one immutable snapshot, operation identity, and provider scope. A missing page, changed snapshot token, broken cursor chain, duplicate receipt ID, page/receipt budget exhaustion, or absent terminal attestation is **incomplete evidence**, not evidence that no conflicting receipt exists.

The prototype requires every page to bind operation ID and exact provider scope; one stable provider snapshot identifier and total receipt count; sequential page index and cursor-in/cursor-out chain; ordered receipt IDs, bounded page size, and explicit terminal flag; and an HMAC-authenticated canonical page envelope in this synthetic model.

The terminal page must have no continuation cursor and the accumulated unique receipt count must equal the signed snapshot total. The caller receives receipt IDs only after the entire chain passes. Any failure returns `incomplete` with no IDs, so a caller cannot accidentally reconcile from a partial prefix.

## Resource-bound encoding correction (R372)

Independent review found that the original implementation serialized a complete page before checking the byte, item-count, and receipt-ID limits. That ordering could allocate an oversized duplicate representation before rejection.

The verifier now performs structural preflight first: exact field types, bounded scope/snapshot/cursor tokens, receipt count, and every receipt-ID length are checked before JSON encoding. It then uses JSONEncoder.iterencode() and accumulates UTF-8 fragments only while the running byte count remains within max_page_bytes; the first fragment that would exceed the budget is rejected without appending it. The page schema is flat and all string fragments are length-bounded before this encoder is called.

Focused regressions replace the bounded encoder with a sentinel that fails if it is invoked for oversized lists, IDs, or cursors. Additional cases verify byte-budget stopping, bounded caller scope tokens, and hard ceilings that prevent callers from raising the protocol limits (32 pages, 10,000 receipts, 100 IDs per page, 65,536 encoded bytes, 256 characters per ID). This establishes ordering and a bounded retained serialization buffer for this synthetic probe; it is not a process-RSS guarantee, a hostile-input HTTP parser bound, or evidence about a provider SDK's allocations.


## Reproduction

```bash
python benchmarks/probe_outbox_receipt_enumeration.py
pytest -q tests/test_outbox_receipt_enumeration.py
```

The standalone smoke covers one complete two-page snapshot and one truncated scan. Focused tests cover snapshot changes, cursor discontinuity/replay, duplicate IDs, false completion, scope mismatch, tampering, strict bounds, and empty snapshots.

## Interpretation and limits

This is a protocol-shape probe, not a provider adapter or a production database implementation. HMAC is a synthetic authentication fixture. A signature proves who attested to a page only if key custody and signature semantics are sound; it does not prove that the provider's snapshot is complete or that its API offers snapshot isolation. Production acceptance must establish from provider contract and sandbox traces that the snapshot token freezes a complete, consistent receipt set; all pages are bound to the same token and scope; the terminal marker and total count are authoritative and authenticated; cursors cannot silently skip, reorder, or omit records; retention and lookup completeness cover the entire reconciliation horizon; and page count, response bytes (65,536 bytes per canonical page in this probe), receipt-ID length (256 characters), item count, and retry/time budgets are bounded.

If the provider cannot make those guarantees, the adapter must preserve `unknown` and require independent/manual reconciliation. A local database transaction cannot repair an incomplete or eventually consistent remote listing.

The helper does not authenticate individual receipts, adjudicate receipt equivocation, or authorize replay. After a complete enumeration, every individual receipt must still pass the existing receipt verifier and all authenticated records must agree on operation, key, scope, digest, and outcome. No production source, schema, API, worker, provider, credentials, or delivery setting is changed.

T2 production Outbox acceptance remains **BLOCKED** pending real-store acceptance, provider-specific sandbox evidence, independent review, and explicit owner authorization.
