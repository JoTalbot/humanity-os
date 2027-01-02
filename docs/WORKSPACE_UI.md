# HUMANITY ONE Local Workspace UI

## Delivery
The FastAPI application serves a responsive single-page interface at `/` and static assets under `/static/`. The interface uses the existing API and does not bypass its authorization boundary.

## Included workflows
- Owner password login and logout using the existing HTTP-only session cookie.
- Knowledge note creation, listing, lexical search, editing, and deletion from the Notes workspace.
- Immutable revision history browsing for each knowledge record; edits preserve prior snapshots and expose revision number, actor, timestamp, and change reason.
- Bounded TXT/Markdown document ingestion and source-chunk search.
- Authenticated PDF/DOCX file upload through the Documents workspace, capped at 10 MiB. PDF OCR is a separate opt-in checkbox; DOCX and ordinary PDF parsing do not enable OCR. Binary parsing remains in the existing isolated local worker and fails closed when its required isolation environment is unavailable.
- Source navigation from document-library entries, search matches, prepared-context citations, and generated-answer citations. The viewer opens the exact indexed chunk, shows its character range, and maps overlapping PDF pages / DOCX paragraphs / table rows from stored parser provenance.
- Open original PDF files in the browser viewer or download original DOCX files through an authenticated, hash-verified, no-store endpoint.
- Explicit document deletion with confirmation. If memory references the document, the UI explains that memory text remains while source links are detached and audited.
- Memory proposal review with pending/approved/rejected filters, explicit approval/rejection, active/archived memory library filters, archive/restore and lifecycle event inspection.
- Security tab with active browser-session inventory, current-session identification, revocation of all other sessions, password change after current-password verification, and recent authentication event history.
- Responsive layouts for desktop and mobile, semantic headings/labels, keyboard focus indicators, live status announcements and reduced-motion handling.

## Session and privacy behavior
The raw CSRF token returned by login is kept only in JavaScript memory. It is not written to localStorage, sessionStorage, cookies, URLs, or logs. Reloading the page clears the in-memory token; the owner signs in again to obtain a fresh CSRF token. The browser sends same-origin requests with credentials and no-store cache behavior.

The HTML, CSS and JavaScript are served by the local application. No remote fonts, CDNs, analytics, telemetry, or third-party scripts are loaded. The UI displays Markdown/document text as textContent and does not render untrusted HTML. Source passages and locator labels are created as text nodes; opening a citation fetches the current document record and selects the exact chunk ID, with offsets and parser locators shown alongside it.

The root page and static assets are exempt from API authentication only so the owner can reach the login screen. They remain behind the ASGI loopback-only peer check. All workspace data endpoints remain authenticated by default.

Session management is available only through an authenticated browser session, not a bearer token. The API returns session timestamps and a current-session flag, never raw session tokens, token hashes, or CSRF hashes. Password rotation verifies the current password, updates the credential atomically, revokes every session, and requires a fresh login. Mutating browser requests remain protected by the existing CSRF middleware.

## Accessibility target
The interface must conform to WCAG 2.2 AA. Current implementation includes semantic headings and labels, keyboard focus indicators, live status announcements, reduced-motion handling, responsive layouts, and text-only rendering of untrusted source content. These are implementation measures, not proof of conformance. Track the complete automated, keyboard-only, screen-reader, contrast, reflow, focus, and target-size verification in [ACCESSIBILITY.md](ACCESSIBILITY.md).

## People & access and the collaboration gate

The owner-only **People & access** section provides local invitation and membership administration. An active Owner can create a single-use invitation for an Editor, Reviewer, or Viewer, choose its bounded expiry, copy the one-time invitation link, inspect pending invitation metadata, and revoke an invitation. The raw invitation link is displayed once; anyone holding an unexpired link can claim it, so share it only with the intended person. Admin and Owner are not invitation roles: Admin promotion is a separate Owner action, and ownership transfer uses a dedicated workflow.

The member list shows account and membership status and lets the Owner change an existing member's role or membership status. Changes are checked again by the server and take effect on the next request, including requests made with an existing session. Reviewer capabilities are managed explicitly rather than inferred from the Reviewer role. The interface prevents changing the role or status of the workspace's only active Owner and explains that another active Owner must be added first; the server-side invariant remains authoritative.

An invited person can use the link to create a local account with a display name, account handle, and password, then sign in. Invitation acceptance creates the account and membership; it does **not** enable access to collaborative workspace records. A non-owner account currently receives an account-active notice and a sign-out action rather than the owner workspace. This is intentional: the non-owner `/v1/*` data-access gate remains fail-closed until the complete 0.3 acceptance matrix, independent review, and explicit release decision are complete. Do not interpret a successful invitation, an active membership, or visible role controls as authorization to enable collaborative data access.

## Limitations
This is an initial interface, not a complete product UI. The indexed source viewer is chunk/locator based; original PDF viewing uses the browser's built-in viewer and DOCX is downloaded, with no custom page thumbnails or annotation. Binary PDF/DOCX upload is available from the Documents workspace; files are sent only to the loopback application and are limited to 10 MiB. Account recovery, MFA, offline service worker, advanced rich-text editor and a formal WCAG conformance audit are not implemented. Owner-controlled invitation and membership administration is implemented in the People & access section, but collaborative data access for invited non-owner accounts remains disabled behind the 0.3 release gate. Knowledge pagination is available in the Notes workspace. Browser security still depends on the local machine and operator. Do not expose the API or UI to a LAN or public internet.

## Knowledge list pagination
The Notes workspace requests 30 knowledge records per page and follows the API-provided opaque `next_cursor`. Previous-page navigation reuses the cursor stack held only in the current page session; changing the search query resets pagination. The UI does not fetch all records eagerly or synthesize cursors. The page indicator reports the current page, while the count is explicitly limited to records shown on that page.

## Knowledge record editing and history
The Notes list exposes Edit, History, and Delete actions per record. Editing uses the existing authenticated `PUT /v1/knowledge/{id}` API and creates an immutable revision; the form exposes the record kind, title, content, and visibility. The History panel reads the API revision snapshots in descending order and renders snapshot content as text, not HTML. Deletion requires browser confirmation and clearly warns that the record and its revision history are removed together. Each complete historical snapshot also offers **Restore this revision**. After explicit confirmation, the UI submits the snapshot's kind, title, content, and visibility through the existing authenticated update API. This creates a new immutable revision; it never rewrites or deletes prior history. Restore fails closed for incomplete snapshots and rechecks the captured history generation, note ID, workspace ID, and workspace-selection epoch before and after confirmation and after the update response. Browser coverage verifies cancellation sends no mutation and confirmation sends the exact snapshot payload once.

## Memory review filters
The proposal queue can be filtered by pending, approved, or rejected status. Only pending proposals expose approve/reject actions. The memory library can be filtered between active and archived items; archive/restore remains an explicit owner action. These filters call the existing status-filtered API endpoints and do not change lifecycle state by themselves.

## Memory workflow pagination
Memory proposals and the approved memory library use server-side keyset pagination with 30 records per page. Each status filter has an independent cursor stack; changing a filter resets only that list to its first page. The API returns an opaque next cursor and does not expose offset-based browsing or load the complete memory store into the browser.

## Color theme
The top-bar theme selector offers System, Light, and Dark modes. System follows the operating system preference; Light and Dark override it immediately. The selected preference is persisted locally under the non-sensitive key `humanity-one-theme`, so it survives page reloads. If browser storage is unavailable or denied, the selector continues to work for the current page and persistence is skipped. No credentials, session identifiers, CSRF tokens, or workspace data are stored in browser storage.

The CI Playwright browser audit verifies computed page colors for System under both operating-system color preferences, verifies that explicit Light and Dark choices override the operating-system preference in both directions, and exercises the native selector with keyboard navigation and visible focus. This is a functional regression check for the theme control, not a complete manual accessibility assessment.

## Copying source passages
Each indexed source passage can be copied together with its source filename, stable document ID, SHA-256 content hash, exact character range, and available PDF/DOCX/OCR locator details. The document ID and content hash distinguish same-named files and re-imported or replaced sources. Copying is an explicit user action and uses the browser Clipboard API; if clipboard access is unavailable or denied, the workspace reports the failure and leaves the source viewer usable.

## Notes search keyboard shortcut

Press `Ctrl+K` (or `⌘K` on macOS) outside an editable field to open the Notes tab and focus the note search input. The shortcut does not intercept key presses while an input, textarea, select, or content-editable element has focus. It uses no browser storage and does not affect authentication, CSRF state, or server-side pagination.

## Remembering the active workspace section

The workspace remembers the last selected section (Overview, Notes, Documents, Memory review, Agents, Security, or People & access) in the current browser tab's `sessionStorage`. After a page reload and the next successful owner sign-in, that section is restored. The preference stores only a fixed section name, never credentials, session identifiers, CSRF tokens, or workspace data. It is scoped to the browser tab, gracefully falls back to Overview when storage is unavailable or invalid, and is cleared on sign-out so another account does not inherit the previous section.

## Notes search shortcut event handling

The Notes search shortcut ignores key events that are already handled by another listener, repeated while a key is held, or part of an active IME composition. This avoids competing with other browser/application shortcuts and preserves text composition workflows. The browser regression audit exercises all three cases in addition to editable-field and Alt-modifier guards.


## Keyboard navigation between workspace sections

When focus is on a section button in the workspace navigation, Left/Right Arrow moves to and opens the previous/next section, wrapping at either end. Home and End move to and open the first or last section. Enter and Space continue to work through the native buttons. Modified shortcuts are left to the browser or assistive technology. This is a convenience layer over ordinary navigation buttons; the UI does not claim an ARIA tab-widget interaction model.


## Clearing Notes search

The Notes search field has a Clear control. It is disabled while the field is empty; activating it clears the raw input, resets the keyset cursor stack to the first page even when the entered text contains only whitespace, reloads the unfiltered first page through the normal input handler, and restores keyboard focus to the search field. This prevents a whitespace-only query from retaining a cursor from a later unfiltered page. The automated browser audit exercises the paginated whitespace-only case and verifies that the clearing request contains neither a search query nor a cursor.

## Copying knowledge notes

Each Notes record exposes a Copy note action that writes its title, a blank-line separator, and the exact note body to the browser clipboard. The action is explicit and does not change the record or create a revision. If the Clipboard API is unavailable or permission is denied, the workspace announces the error and leaves the Notes list available. The browser regression checks exact copied text, rejected writes, and an unavailable Clipboard API.

## Downloading knowledge revisions

Each revision in a note's History panel offers a Download revision Markdown action. The UTF-8 file contains the immutable historical snapshot title and body plus revision number, actor, timestamp, and change reason. Metadata values are kept on one line, the filename is derived from the snapshot title and revision number, and the browser creates the file locally. This is read-only: it does not call an API, alter the note, or create another revision. The browser audit checks the exact historical payload, metadata, safe filename, and success announcement.

## Downloading knowledge notes

Each Notes record offers a Download Markdown action. It saves a UTF-8 `.md` file containing the note title as a Markdown heading followed by the complete note body. The filename is derived from the title with filesystem-unsafe characters replaced, bounded to 80 ASCII characters, and falls back to `knowledge-note.md` when the title has no usable characters. Downloading is performed locally in the browser and does not call an API, change the note, or create a revision.

## Password visibility controls

Password fields on sign-in, invitation acceptance, and password-change forms expose a separate **Password visibility** toggle. Its accessible name remains stable while `aria-pressed` communicates whether the password is revealed; the input remains masked by default. The control does not submit the form or persist the password, and password autocomplete and authentication behavior remain unchanged. The browser audit verifies reveal and re-mask behavior for all five password fields.

## Downloading a complete workspace backup

The Security section exposes a Download workspace backup action backed by the authenticated GET /v1/workspace/export endpoint. The browser downloads the returned versioned JSON document as humanity-os-workspace-export.json by re-serializing the parsed JSON value with stable pretty-printing, and announces success or the API error. JSON values are preserved; the original HTTP response byte representation is not. The export contains private workspace data and should be stored securely. The browser does not cache the response or write a copy to browser storage. A browser regression verifies the serialized JSON value, filename, success announcement, and that failed exports do not trigger a download.


## Exporting all Notes as Markdown

The Notes workspace offers **Export all Markdown**. It follows the authenticated keyset cursor until every record matching the current search has been retrieved, then downloads one UTF-8 Markdown file containing each note's title, ID, kind, visibility, revision, and exact content. The current search filter is applied to every page. Export stops without downloading if pagination repeats a cursor, a response is malformed, or the selected workspace changes while pages are being read. A workspace-selection generation guard also catches switching away and back to the same workspace while a request is in flight. The export is read-only and does not create revisions or change records. It may contain private workspace data and must be stored securely. The browser audit verifies a filtered two-page export, exact note content and metadata, repeated-cursor and malformed-page rejection, a failed later page, and a workspace switch-away-and-back while a page request is pending; all failure paths must avoid creating a download.

## Preventing stale Notes search responses

Notes list requests are guarded by a monotonically increasing request generation and a snapshot of the query, cursor, page, selected workspace, and workspace-selection epoch. A response or error is ignored if a newer request has started or any part of that snapshot has changed. This prevents a slow earlier search from replacing newer results, pagination state, or current status with a stale failure. Browser regression coverage deliberately resolves overlapping requests out of order and verifies that neither stale successful responses nor stale errors replace the latest search results.


## Filtering Notes revision history

The Notes History panel provides a local filter across the latest 100 revisions returned by the authenticated revision-history request. It matches revision number, actor, timestamp, change reason, and snapshot title/content without making additional requests or changing stored history. The result count distinguishes visible matches from the number of loaded revisions; an explicit empty state appears when nothing matches. Clearing the filter restores the loaded list. This is a client-side filter over the loaded window, not a server-side search or a guarantee that older revisions beyond the API limit are included. Browser regression covers snapshot-content and change-reason matching, zero-result feedback, and clearing the filter.


## Preventing stale Notes History responses

Notes revision-history requests are guarded by a monotonically increasing request generation and a snapshot of the selected workspace ID and workspace-selection epoch. A response or error is ignored when a newer History request starts, the workspace changes (including leaving and reselecting the same workspace), History is closed, the editor is opened, or the selected note is deleted. Leaving or changing a workspace also clears the in-memory revision list and hides the History panel so previously viewed private snapshots are not left visible in the next workspace. When History opens, the panel appears immediately with a loading state and remains closable while the request is pending; previous snapshots are cleared before loading. A failed current request leaves an explicit error state, while stale responses cannot restore content. The browser regression resolves overlapping requests out of order, injects a stale HTTP 503, closes History during a pending request, switches workspace through sign-out/reselection, and deletes the selected note while a request is pending.

## Overview recent activity

The Overview dashboard shows up to four recent source documents and four recent local agent runs alongside the existing Notes and Memory review summaries. Document cards expose filename, media type, size and chunk count only; they do not render source text. Agent cards show profile/tool, run status, timestamp and run ID, not raw tool output. The section header links navigate to Documents and Agents, and each document card can open its corresponding source record. The preview lists reuse the authenticated Documents and Agent Runs endpoints; they do not add network calls or background polling. Each preview request captures the selected workspace ID and selection epoch and ignores stale responses. Signing out invalidates pending preview requests and clears their rendered private summaries.


## Document library filters

The Documents library loads 30 records per page through the existing authenticated `/v1/documents` endpoint. Previous/Next navigation follows an opaque keyset cursor bound to the selected workspace and principal; a missing cursor starts at page one, while an explicitly empty or malformed cursor is rejected with HTTP 422. It does not fetch the complete library or expose offset-based browsing. Filename/type filters, sorting, and CSV export operate only on the currently loaded page, and the count explicitly reports that page's matching/loaded records. The CSV contains filename, media type, character count, chunk count, and content hash; it is UTF-8 with a BOM, quotes every cell, and prefixes spreadsheet formula-leading text values with an apostrophe to reduce formula-injection risk. Workspace changes reset pagination, clear the previous page and source viewer, and invalidate pending source-detail requests.


## Downloading original PDF and DOCX sources

The document source viewer exposes separate **Open original** and **Download original** actions for uploaded binary sources. Opening preserves the browser's native PDF viewer behavior; downloading fetches the authenticated source endpoint as a Blob and saves the original filename without re-encoding or reconstructing the file. The request includes the selected workspace header, same-origin credentials, and no-store cache policy. A workspace-selection epoch guard discards a completed response if the user switches workspace while the download is pending. A separate authentication-session generation guard also discards pending success and failure responses after sign-out or session replacement, and prevents stale requests from changing the current button state. The filename is reduced to its final path component and control characters are replaced before it is assigned to the download link. Browser regressions verify exact binary-byte preservation, safe filename handling, and suppression of a pending download released after sign-out.


## Sorting the document library

The loaded Documents window can be sorted locally by its existing recent-first API order, filename ascending or descending, or extracted text length (largest first). Sorting composes with filename and file-type filters and does not issue additional requests, alter server-side ordering, or claim to sort by original binary file size. Changing workspaces resets sorting to the default recent-first order. The browser regression checks all sort directions and confirms that sorting preserves the original API order when reset.


## Exporting the filtered Documents list

The Documents library offers **Download filtered CSV** for the currently loaded records. The export uses the same filename/type filters and local sort order shown on screen, and includes document ID, filename, media type, extracted character count, chunk count, and content hash. It does not fetch additional pages or source contents: the file is explicitly limited to the up-to-50 most recent records already loaded in the workspace. The CSV is UTF-8 with a BOM for spreadsheet compatibility, quotes every cell, and prefixes spreadsheet formula-leading text values with an apostrophe to reduce formula-injection risk. The action is disabled when the current filters match no loaded documents.



## Copying a document reference

The source viewer provides **Copy document reference** independently of passage copying. It places the document filename, stable document ID, media type, extracted character and chunk counts, and SHA-256 content hash on the clipboard; parser/version and page count are included when available. This is useful when citing or discussing a whole source rather than a particular passage. The action uses the browser Clipboard API only after an explicit click. If clipboard access is unavailable or denied, the viewer stays open and a visible status explains the failure.

## Downloading verified extracted text

The source viewer offers **Download extracted text** when indexed chunks are available. The action reconstructs the complete text in Unicode code-point order, checks chunk ordinals, declared chunk count, contiguous coverage and overlapping characters, then verifies the UTF-8 bytes against the document SHA-256 before creating a plain-text download. Missing, malformed, conflicting, incomplete or hash-mismatched content fails closed without producing a file. The filename is reduced to a safe final path component and receives an `.extracted.txt` suffix. Pending verification is discarded if the selected workspace or authentication session changes. This is a download of the indexed extracted text, not the original PDF/DOCX bytes; use **Download original** for the uploaded source.


## Sorting the current Notes page

The Notes list can be sorted locally by title (A–Z or Z–A) or knowledge kind while preserving the default recent-first server order as the reset option. Sorting only rearranges the current page of up to 30 records already returned for the active search; it does not fetch more records, alter the cursor, change the server's search/ranking semantics, or claim to sort the complete workspace. Changing workspaces clears the rendered page and resets sorting to recent order. The browser regression verifies each order and confirms that sort changes issue no additional API requests.


## Preventing stale document search and context results

Document chunk search and local context preparation are bound to the submitted query, selected workspace ID and selection epoch, and authentication-session generation. A response or error is ignored when a newer request starts, the query changes, the workspace changes (including sign-out/reselection), or the authentication session is replaced. Starting a new query clears prior results immediately; changing workspaces and signing out clear both search and prepared-context content. Local context preparation remains local and does not invoke a model. The browser audit releases delayed search and context responses after sign-out and query changes and verifies that stale private results cannot repopulate either panel. It attempts the distinct workspace-selection race only when the account has an alternate workspace membership; on a single-workspace account that path is explicitly reported as NOT EXERCISED, not as passed.


## Documents search keyboard shortcut

Press `Ctrl+Shift+K` (or `⌘+Shift+K` on macOS) outside an editable field to open the Documents tab and focus/select the document search query. The shortcut is ignored while an input, textarea, select, or content-editable element has focus, during IME composition, for repeated keydown events, when another handler has already prevented the event, or while the workspace is signed out. It does not save a shortcut-specific preference, change the query, or submit a search. The normal workspace-tab navigation still updates the existing session-scoped active-tab state.

## Grounded answer lifecycle

A generated grounded answer belongs to the exact query, selected workspace, and authentication session that initiated it. Changing the document query, switching workspaces, or signing out clears the displayed answer and resets the provider-consent checkbox. A delayed answer response is discarded if any of those boundaries changed while the provider request was in flight. Provider consent is therefore per request and does not carry over to a different query or session.


## Copying grounded answers with citations

Each generated grounded answer includes an explicit **Copy answer with citations** action. The copied Markdown contains the submitted query, provider and model labels, the answer text, and every returned source citation with its document ID, chunk ID, and character range. The action does not make another provider request, change stored workspace data, or imply that citation provenance proves semantic entailment. Clipboard failures are announced without removing the on-screen answer. Citation metadata is escaped for Markdown delimiters, and the browser audit exercises successful click and keyboard activation plus clipboard denial.


## Downloading grounded answers

Each generated grounded answer offers **Download answer Markdown** alongside the copy action. The downloaded UTF-8 Markdown uses the same artifact builder as the clipboard action, preserving the submitted query, provider/model labels, answer text, and escaped source citation metadata. The filename is derived from a sanitized query slug. This is a client-side export: it makes no additional provider request and does not write answer content into workspace storage. The browser audit verifies the downloaded Blob's MIME type, filename, answer text, and escaped citation references.


## Agent run history filters

The Agents workspace can filter the latest 30 loaded run records by status and agent profile, and search the loaded metadata case-insensitively across profile, tool, status, start timestamp, run ID, and error code. Filters are client-side over the bounded response already fetched by the existing authenticated `GET /v1/agents/runs?limit=30` endpoint; changing a filter does not issue another API request or imply that older runs were searched. The count explicitly says how many loaded records match. A Clear filters action resets search, status, and profile in one step and is disabled when no filters are active. Empty states distinguish a workspace with no runs from a filtered-out result set. Changing workspaces clears the in-memory run list and resets all filters before new workspace data is loaded. No raw tool arguments or results are exposed by the filter UI.


## Copying an individual grounded-answer citation

Each source row in a generated grounded answer offers **Copy citation** alongside **Open source passage**. The copied plain-text reference includes the citation ID, filename, document ID, chunk ID, and character offsets, plus an excerpt-truncated marker when applicable. ASCII control characters and Unicode line separators in metadata are normalized to spaces so a filename or identifier cannot inject additional lines or control characters into the copied reference. Copying is local and read-only: it does not call an API or change source documents. Clipboard failures are announced without removing the answer or its source rows.


## Exporting filtered agent run history

The Agents history panel offers **Download filtered CSV** for the records currently shown after the search, status, and profile filters. Export is limited to the latest 30 run records already loaded for the selected workspace; it does not fetch older history or make another API request. The CSV contains only run ID, agent profile ID, tool name, status, start timestamp, and error code. Tool arguments, tool results, traces, session identifiers, and secrets are never included. The UTF-8 CSV includes a BOM, quotes every cell, escapes embedded quotes, uses CRLF rows, and prefixes spreadsheet-formula-leading values with an apostrophe. The action is disabled when no loaded records match the current filters. Changing workspaces or signing out clears the in-memory history, so cleared records cannot be exported.


## Exporting filtered agent run history as JSON

The Agents history panel also offers **Download filtered JSON**. It exports only the latest 30 run records already loaded for the selected workspace and applies the same search, status, and profile filters as the visible list and CSV export. Each record is projected onto an explicit six-field allowlist: run ID, agent profile ID, tool name, status, start timestamp, and error code. Runtime arguments, results, traces, worker/session identifiers, and other unlisted fields are excluded even if present in an API object. The action is local and read-only: it makes no API request, uses a pretty-printed UTF-8 JSON file, and revokes its temporary object URL after download. The control is disabled when no loaded records match. This is not a full-history export; older runs are not fetched.


## Filtering agent run history by date

The Agents history panel includes inclusive **From date** and **Through date** filters. They compare the calendar-date prefix of each run's ISO start timestamp and combine with the existing search, status, and profile filters. A record with a missing or malformed start-date prefix is excluded whenever either date bound is active. Date filtering applies only to the latest 30 records already loaded for the selected workspace; it does not fetch older runs or issue another request. **Clear filters** resets both date bounds along with the other filters, and CSV/JSON exports use the same resulting filtered set. If both bounds are set and **From date** is later than **Through date**, the empty state explains that the range must be corrected.


## Sorting agent run history

The Agents history panel can sort the latest 30 loaded runs by newest first (default), oldest first, profile A–Z, or status A–Z. Sorting is local and does not request older history. The same sorted, filtered records are used by CSV and JSON downloads. **Clear filters**, workspace changes, and sign-out restore the default newest-first order. The sort selector is keyboard-operable and has an explanatory hint.


## Choosing the agent run history load size

The Agents history panel can load the latest 30, 50, or 100 run records for the selected workspace. The default remains 30; changing the selector makes one authenticated request to the existing `GET /v1/agents/runs` endpoint with the selected `limit` (the API maximum is 100). Search, status/profile/date filters, sorting, and CSV/JSON exports operate only on the records returned by that request. Changing a filter remains local and does not make another request. This is a bounded recent-history view, not pagination or a claim that older runs were searched. Signing out and switching workspaces restore the default 30-record setting.


## Agent run history loading status

The Agents workspace announces when recent run history is loading, when the selected workspace has loaded its recent runs, and when a current request fails. A failed refresh leaves the previously loaded records and filters intact and explains that the owner can retry with Refresh. Responses and errors from stale requests or a workspace that has changed are ignored, so an old request cannot overwrite the current workspace status. This status describes only the selected workspace and configured record limit; it does not imply that older history beyond the loaded limit has been fetched.


## Recovering from agent run history load failures

When changing the requested history size fails, the Agents panel restores the last successfully loaded size and keeps the previously loaded records and exports available. The selected size and visible count therefore continue to describe the records actually displayed rather than a failed request. A later retry can request the new size again. Stale failures from superseded requests or a changed workspace remain ignored.
