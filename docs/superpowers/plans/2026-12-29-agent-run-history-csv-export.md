# Agent Run History CSV Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Export the currently filtered, already-loaded agent run metadata as a safe CSV file.

**Architecture:** Reuse one client-side filter function for rendering and export. Build the CSV entirely in the browser from the existing 30-record response; do not add an endpoint or expose execution payloads.

**Tech Stack:** Existing vanilla JavaScript UI, HTML, Markdown documentation, pytest UI regression tests.

**Spec:** `docs/superpowers/specs/2026-12-29-agent-run-history-csv-export-design.md`

## Global Constraints
- Export only the latest 30 records already loaded in the selected workspace.
- Export only `id`, `agent_id`, `tool_name`, `status`, `started_at`, and `error_code`.
- Never export arguments, results, traces, session identifiers, or secrets.
- Preserve current filter semantics and avoid additional API requests.
- Use UTF-8 BOM, CRLF, quoted cells, formula neutralization, and object-URL cleanup.

## Review Focus
- No matching records: button disabled and no empty CSV generated.
- Formula-leading metadata: neutralized before spreadsheet use.
- Embedded commas, quotes, and newlines: encoded as quoted CSV cells.
- Workspace change/sign-out: cleared records cannot be exported.
- Filters changed after load: export must match the rendered list, not all loaded records.

---

### Task 1: Add the export UI and shared filter projection

**Files:**
- Modify: `src/humanity_os/static/index.html`
- Modify: `src/humanity_os/static/app.js`
- Test: `tests/test_workspace_ui.py`

**Interfaces:**
- Produces `getFilteredAgentRuns()`, returning the filtered subset of the current `agentRunItems`.
- Produces `exportAgentRunsCsv()`, exporting the same subset rendered by `renderAgentRuns()`.

- [ ] Add a focused regression test asserting the Agents panel has a disabled export button, the filter projection is shared by rendering/export, and only the six allowed metadata columns are serialized.
- [ ] Add a **Download filtered CSV** button beside Refresh in the Agents history heading.
- [ ] Extract the existing filter predicate into `getFilteredAgentRuns()`; update `renderAgentRuns()` to use it and update the export button disabled state from its length.
- [ ] Implement CSV cell escaping, formula neutralization, UTF-8 BOM/CRLF serialization, date-stamped filename, and object-URL cleanup.
- [ ] Wire the button to the local export function; do not call the API.
- [ ] Update `docs/WORKSPACE_UI.md` to document the loaded-record limit, current-filter semantics, metadata-only fields, and formula-injection protection.
- [ ] Run the focused pytest test, then the affected UI test module and repository quality workflow if available; report exact results.

