# Agent Run History CSV Export

## Intent
Let a workspace owner preserve or analyze the currently filtered local-agent run history without exposing execution payloads or making another API request.

## Goals
- Add a **Download filtered CSV** action to the Agents history panel.
- Export only the latest 30 run metadata records already loaded in the current workspace and matching the visible search, status, and profile filters.
- Include only `id`, `agent_id`, `tool_name`, `status`, `started_at`, and `error_code`.
- Use UTF-8 with BOM, CRLF rows, quoted cells, and spreadsheet-formula neutralization consistent with the Documents CSV export.
- Disable the action when no loaded runs match; keep the export local and read-only.

## Non-goals
- No server/API changes, pagination, background requests, or export of older runs.
- No raw arguments, tool results, stack traces, session identifiers, or workspace secrets.
- No changes to run retention or authorization.

## Constraints
- Preserve the existing 30-record cap and explicit “loaded runs” wording.
- Reuse the current client-side filters; do not duplicate filter semantics.
- Follow existing DOM construction, notification, and object-URL cleanup patterns.
- Changing workspace/signing out already clears run data; the export must always derive from the current in-memory list.

## Approaches
1. Add a CSV export over the existing filtered in-memory list (chosen): minimal, no new API surface, and exports exactly what the user sees.
2. Add a server-side export endpoint: rejected because it expands API/security scope and could imply complete-history export beyond the currently bounded UI.
3. Export all 30 unfiltered runs: rejected because it would not match the visible filtered result set.

## Design
Extract the current filter predicate into `getFilteredAgentRuns()`, use it from `renderAgentRuns()` and `exportAgentRunsCsv()`, and add a button beside Refresh. CSV columns are fixed to the six non-payload metadata fields above. Escape double quotes, quote every cell, and prefix values whose first non-whitespace character is `=`, `+`, `-`, or `@` (or which begin with tab/CR) with an apostrophe. Empty matches produce no file. Filename: `humanity-os-agent-runs-YYYY-MM-DD.csv`.

## Acceptance
- The button is disabled for an empty filtered result and enabled when at least one loaded run matches.
- Export follows the visible filters and is limited to loaded records.
- CSV formula-leading values are neutralized and all cells are quoted.
- No tool arguments/results or extra API calls are included.
- A focused workspace UI regression test and the affected quality/browser checks pass.
