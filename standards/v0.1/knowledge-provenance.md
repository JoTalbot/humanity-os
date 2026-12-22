# Knowledge Provenance Contract

**Version:** 0.1  
**Status:** Proposed  
**Date:** 2026-12-22  
**License of this specification:** CC0-1.0 (recommended; final decision pending)  
**Applies to:** HUMANITY OS and any conforming implementation  

## 1. Purpose and Scope

This contract defines how a knowledge system must represent the relationship between a knowledge record and the sources offered in its support, refutation, or context.

A statement is not made true by being stored, repeated by an agent, assigned a confidence score, or linked to a source. Provenance records the *claimed relationship* between content and sources; it does not certify truth, entailment, or independent verification.

This contract is normative for any implementation that claims conformance to HUMANITY OS Knowledge Provenance Contract v0.1.

### 1.1 Out of scope

- Semantic support / entailment checking (see Independent Evidence Verification Contract)
- Automatic fetching or validation of remote URIs
- Content-addressed blob storage or independent hash computation by the system
- Multi-record source registries or cross-record evidence linking (future versions may add these)

## 2. Normative Language

The key words **MUST**, **MUST NOT**, **SHOULD**, **SHOULD NOT**, and **MAY** are to be interpreted as described in RFC 2119.

## 3. Data Model

### 3.1 Sources

A knowledge record **MAY** contain a `sources` array. Each source entry **MUST** contain:

| Field              | Required | Description |
|--------------------|----------|-------------|
| `id`               | MUST     | Stable identifier unique within the parent record |
| `uri`              | MUST     | URI or other locator of the source |
| `title`            | MAY      | Human-readable title |
| `publisher`        | MAY      | Publisher or originator |
| `published_at`     | MAY      | Publication timestamp |
| `accessed_at`      | MAY      | Access / retrieval timestamp |
| `content_hash`     | MAY      | SHA-256 digest of a clearly defined representation of the source content |

Rules:

- Source `id` values **MUST** be unique within the parent knowledge record.
- If `content_hash` is present it **MUST** be exactly 64 hexadecimal characters (SHA-256).
- The system **MUST NOT** treat the mere presence of a URI as proof that the content was fetched, verified, or is still available.
- The system **MUST NOT** independently compute or re-compute `content_hash` unless a future version of this contract explicitly requires it. The hash is supplied by the caller and stored as-is.

### 3.2 Evidence

A knowledge record **MAY** contain an `evidence` array. Each evidence entry **MUST** contain:

| Field          | Required | Description |
|----------------|----------|-------------|
| `id`           | MUST     | Stable identifier unique within the parent record |
| `source_id`    | MUST     | Reference to a `sources[].id` declared in the same record |
| `relation`     | MUST     | One of: `supports`, `refutes`, `mentions`, `context` |
| `excerpt`      | MAY      | Bounded, user-supplied text excerpt |
| `locator`      | MAY      | Page, section, timestamp, paragraph, or other intra-source pointer |

Rules:

- Evidence `id` values **MUST** be unique within the parent knowledge record.
- Every `source_id` **MUST** reference a source declared in the same record’s `sources` array.
- An implementation **MUST** reject evidence that points to an undeclared source.

### 3.3 Legacy field

For backward compatibility with early HUMANITY OS 0.1 records, a top-level `source_uri` field **MAY** still be accepted. New conforming writers **SHOULD** prefer the `sources` + `evidence` model.

## 4. Semantics of Relations

| Relation   | Meaning |
|------------|---------|
| `supports` | The author asserts that the source supports the knowledge record’s claim(s). This is **not** an independently verified conclusion. |
| `refutes`  | The author asserts that the source refutes or contradicts the knowledge record’s claim(s). |
| `mentions` | The source discusses the subject without necessarily supporting or refuting it. |
| `context`  | The source provides background or contextual information. |

Additional rules:

- Excerpts are user-supplied bounded text. They **MUST NOT** be treated as a substitute for the source itself.
- Missing sources mean provenance is unknown. They **MUST NOT** be interpreted as evidence that a record is false.
- A system **MUST NOT** silently upgrade `mentions` or `context` into `supports` / `refutes`.

## 5. Privacy and Sharing

- Knowledge visibility **defaults to private**.
- Source metadata and excerpts **inherit** the visibility of the parent knowledge record.
- When a record is shared or published, its attached provenance and excerpts are shared with it. Conforming clients **MUST** make this consequence visible to the user before the share/publish action is confirmed.
- An implementation **MUST NOT** expose private provenance of a private record through any public or federated interface.

## 6. Evolution and Compatibility

- The `sources` and `evidence` fields are additive and default to empty arrays. Existing records that lack them **MUST** remain readable.
- Future versions of this contract **MAY** introduce independently addressable source and evidence records, content-addressed blobs, verification receipts, and conflict-resolution events. Those features are **not** implied by v0.1.
- A conforming implementation of v0.1 **MUST** accept records that conform to this version and **SHOULD** ignore unknown fields added by later versions (forward compatibility).

## 7. Conformance

An implementation may claim:

> “Conforms to HUMANITY OS Knowledge Provenance Contract v0.1”

if and only if it satisfies all **MUST** and **MUST NOT** requirements in this document.

Recommended evidence of conformance:

- Automated tests that reject evidence pointing to undeclared sources
- Tests that enforce uniqueness of source and evidence IDs within a record
- Tests that enforce the 64-hex character constraint on `content_hash`
- Documentation that the system does not claim truth or independent verification merely because provenance is stored
- Client behaviour that surfaces the privacy consequence of sharing a record together with its provenance

A claim of conformance **MUST NOT** be interpreted as a claim that the implementation verifies semantic support, entailment, or the continued availability of remote sources.

## 8. Relationship to Other Contracts

- **Independent Evidence Verification Contract** — defines what (if anything) is checked beyond stored provenance.
- **Claim-Centric Knowledge Graph Contract** — defines how claims themselves are represented and related.
- **Canonical Data Model** — defines shared identifiers, visibility, and versioning primitives used by this contract.

## 9. Change Log

| Version | Date       | Changes |
|---------|------------|---------|
| 0.1     | 2026-12-22 | Initial Proposed version extracted and normalised from the HUMANITY OS internal specification. |

## 10. References

- HUMANITY OS Constitution (Draft) — principles of knowledge integrity and personal sovereignty
- RFC 2119 — Key words for use in RFCs to Indicate Requirement Levels
