from pathlib import Path

from fastapi.testclient import TestClient

from humanity_os.app import create_app


def test_workspace_ui_and_assets_are_served_without_unlocking_api(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/")
    assert home.status_code == 200
    assert home.headers["cache-control"] == "no-store"
    assert "HUMANITY ONE" in home.text
    assert 'id="theme-mode"' in home.text
    assert '<option value="system" selected>System</option>' in home.text
    assert '<option value="light">Light</option>' in home.text
    assert '<option value="dark">Dark</option>' in home.text
    assert 'id="memory-proposal-form"' in home.text
    assert 'id="provider-consent"' in home.text
    assert 'id="agent-form"' in home.text
    assert 'id="notes-prev"' in home.text
    assert 'id="notes-next"' in home.text
    assert 'id="note-edit-form"' in home.text
    assert 'id="note-edit-id" type="hidden"' in home.text
    assert 'id="proposal-status-filter"' in home.text
    assert 'id="memory-status-filter"' in home.text
    assert 'id="note-history-panel"' in home.text
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/v1/knowledge").status_code == 401


def test_workspace_ui_and_static_assets_keep_loopback_boundary(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("192.0.2.20", 50000),
    )
    assert client.get("/").status_code == 403
    assert client.get("/static/app.js").status_code == 403
    assert client.get("/health").status_code == 403


def test_workspace_ui_contains_no_remote_assets_or_persistent_token_storage(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert "https://" not in html
    assert "localStorage" not in script
    assert 'const rememberedTabStorageKey="humanity-one-active-tab"' in script
    assert "sessionStorage.setItem(rememberedTabStorageKey,tab)" in script
    assert "sessionStorage.getItem(rememberedTabStorageKey)" in script
    assert "sessionStorage.removeItem(rememberedTabStorageKey)" in script
    assert 'sessionStorage.setItem("csrfToken"' not in script
    assert 'sessionStorage.setItem("session"' not in script
    assert "credentials:" in script and '"same-origin"' in script
    assert "X-CSRF-Token" in script
    assert 'api("/v1/memory/proposals"' in script
    assert '$("#proposal-status-filter").addEventListener("change"' in script
    assert '$("#memory-status-filter").addEventListener("change"' in script
    assert "allow_provider_processing:true" in script
    assert 'api("/v1/models/capabilities")' in script
    assert 'api("/v1/agents/"+encodeURIComponent' in script
    assert "/approve" in script and "/reject" in script
    assert "sourceAction(proposal.source_document_id,proposal.source_chunk_id)" in script
    assert 'actionButton("Open source passage"' in script


def test_notes_ui_uses_server_cursor_pagination_without_client_side_record_accumulation(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert "notesCursorStack" in script
    assert 'params.set("cursor",cursor)' in script
    assert '$("#notes-next").disabled=!notesNextCursor' in script
    assert 'api("/v1/knowledge/"+encodeURIComponent(id),{method:"PUT"' in script
    assert "/revisions?limit=100" in script


def test_theme_override_styles_and_mobile_layout(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    css = client.get("/static/styles.css").text
    assert 'option[value="light"]:checked' in css
    assert 'option[value="dark"]:checked' in css
    assert "color-scheme:light" in css
    assert "color-scheme:dark" in css
    assert "@media(max-width:420px)" in css
    assert ".connection-state{display:none}" in css


def test_source_viewer_can_copy_passage_with_source_provenance(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert 'actionButton("Copy passage & source"' in script
    assert "navigator.clipboard.writeText" in script
    assert "chunk.content" in script
    assert '"Source: "+doc.filename+" · document "+doc.id+" · SHA-256 "+doc.content_hash' in script
    assert "describeSourceLocator" in script
    assert "Clipboard access is unavailable" in script

def test_notes_page_sort_is_local_and_resets_on_workspace_change(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text

    assert 'id="note-sort"' in html
    assert '<option value="recent">Recent (server order)</option>' in html
    assert '<option value="title-asc">Title A–Z</option>' in html
    assert '<option value="title-desc">Title Z–A</option>' in html
    assert '<option value="kind-asc">Kind A–Z</option>' in html
    assert "let notesPageItems=[]" in script
    assert "function renderNotesPage()" in script
    assert 'notesPageItems=items;\n renderNotesPage();' in script
    assert 'items.sort(byTitle)' in script
    assert 'items.sort((a,b)=>byTitle(b,a))' in script
    assert 'items.sort(byKind)' in script
    assert '$("#note-sort").addEventListener("change",renderNotesPage)' in script
    reset = script.split("function setSelectedWorkspaceId", 1)[1].split("let statusTimeout", 1)[0]
    assert 'notesPageItems=[];$("#note-sort").value="recent";renderNotesPage();' in reset
    renderer = script.split("function renderNotesPage()", 1)[1].split('renderList($("#notes-list")', 1)[0]
    assert "api(" not in renderer
    assert 'notesPageItems.slice()' in renderer
    assert 'renderList($("#notes-list"),items' in script.split("function renderNotesPage()", 1)[1].split("async function loadNotes()", 1)[0]


def test_notes_search_ignores_stale_out_of_order_responses(tmp_path):
    from pathlib import Path

    script = (Path(__file__).resolve().parents[1] / "src" / "humanity_os" / "static" / "app.js").read_text()
    browser_audit = (Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs").read_text()

    assert "let notesLoadGeneration=0" in script
    assert "requestId===notesLoadGeneration" in script
    assert "workspaceSelectionEpoch===workspaceEpoch" in script
    assert "notesCursorStack.length===page" in script
    assert "if(!isCurrent())return" in script
    assert "async function verifyNotesSearchRace()" in browser_audit
    assert "Out-of-order Notes search response replaced the latest query." in browser_audit
    assert "Stale Notes search failure replaced the current results." in browser_audit



def test_notes_search_keyboard_shortcut_is_discoverable_and_ignores_editable_controls(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'aria-keyshortcuts="Control+K Meta+K"' in html
    assert 'id="note-search-shortcut-hint"' in html
    assert "function handleNotesSearchShortcut(event)" in script
    assert 'document.addEventListener("keydown",handleNotesSearchShortcut)' in script
    assert 'event.key.toLowerCase()!=="k"' in script
    assert "event.defaultPrevented||event.isComposing||event.repeat" in script
    assert 'target.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)' in script
    assert "search.focus();" in script and "search.select();" in script
    load_people_access = script.split("async function loadPeopleAccess()", 1)[1].split("async function refreshAll()", 1)[0]
    assert 'document.addEventListener("keydown"' not in load_people_access
    assert "localStorage" not in script


def test_workspace_tab_preference_is_session_scoped_and_cleared_on_signout(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert 'const rememberedTabStorageKey="humanity-one-active-tab"' in script
    assert 'const workspaceTabNames=new Set(["overview","notes","documents","memory","agents","security","members"])' in script
    assert "function readRememberedWorkspaceTab()" in script
    assert 'workspaceTabNames.has(tab)?tab:"overview"' in script
    assert 'function clearRememberedWorkspaceTab()' in script
    assert "clearRememberedWorkspaceTab();" in script
    assert 'setActiveWorkspaceTab(rememberedTab,{persist:false,loadContent:false})' in script
    assert "localStorage" not in script
    assert "csrfToken" not in script.split("function readRememberedWorkspaceTab()", 1)[1].split("function clearRememberedWorkspaceTab()", 1)[0]


def test_workspace_section_navigation_supports_arrow_and_boundary_keys(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert 'const workspaceTabNavigation=document.querySelector(".tabs")' in script
    assert 'event.key==="ArrowRight"' in script
    assert 'event.key==="ArrowLeft"' in script
    assert 'event.key==="Home"' in script
    assert 'event.key==="End"' in script
    assert "next.focus();" in script
    assert "setActiveWorkspaceTab(next.dataset.tab);" in script



def test_notes_search_clear_resets_keyset_cursor_for_whitespace_query(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'id="clear-note-search"' in html
    assert "notesCursorStack=[null];notesQuery=null;" in script
    assert '$("#clear-note-search").addEventListener("click"' in script
    assert '$("#clear-note-search").disabled=!$("#note-search").value' in script


def test_notes_can_download_markdown_without_mutating_the_record(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert "function downloadNoteAsMarkdown(note)" in script
    assert 'new Blob([markdown],{type:"text/markdown;charset=utf-8"})' in script
    assert 'link.download=filenameBase+".md"' in script
    assert 'actionButton("Download Markdown",()=>downloadNoteAsMarkdown(note))' in script
    assert "URL.revokeObjectURL(url)" in script



def test_note_revision_history_can_be_downloaded_as_markdown_without_mutation(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert "function downloadNoteRevisionAsMarkdown(revision)" in script
    assert 'actionButton("Download revision Markdown",()=>downloadNoteRevisionAsMarkdown(revision))' in script
    assert 'link.download=filenameBase+"-revision-"+safeRevision+".md"' in script
    assert 'const safeRevision=Number.isSafeInteger(revisionNumber)&&revisionNumber>0?String(revisionNumber):"unknown"' in script
    assert '"- Actor: "+singleLine(revision.actor)' in script
    assert '"- Change reason: "+singleLine(revision.change_reason)' in script
    assert 'String(snapshot.content??"")' in script
    assert "Revision Markdown downloaded." in script
    assert "URL.revokeObjectURL(url)" in script


def test_notes_can_copy_content_with_graceful_clipboard_failure(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert 'actionButton("Copy note",()=>copyNoteContent(note))' in script
    assert "async function copyNoteContent(note)" in script
    assert 'navigator.clipboard.writeText((note.title||"Untitled")' in script
    assert 'notify("Note copied.")' in script
    assert "Clipboard access is unavailable in this browser context." in script


def test_workspace_ui_supports_authenticated_pdf_docx_upload_and_opt_in_ocr(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'id="document-binary-file"' in html
    assert 'accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"' in html
    assert 'id="document-ocr" type="checkbox" disabled' in html
    assert "Maximum 10 MiB" in html
    assert "TXT, Markdown, PDF and DOCX" in html
    assert "Add text, Markdown, PDF, or DOCX source files." in html
    assert 'if(options.body!==undefined&&!(options.body instanceof Blob))' in script
    assert 'api("/v1/documents/file?"+params.toString()' in script
    assert 'headers:{"Content-Type":mediaType}' in script
    assert 'file.size>10*1024*1024' in script
    assert 'params.set("ocr","true")' in script
    assert 'updateDocumentOcrAvailability' in script
    assert "Run OCR for scanned PDF pages (optional)" in html
    upload_handler = script.split('$("#upload-binary-document").addEventListener("click"', 1)[1].split('$("#document-search-form")', 1)[0]
    assert "await loadDocuments(true)" in upload_handler
    assert "Source file uploaded, but the document list could not be refreshed." in upload_handler
    assert "Use Refresh to try again." in upload_handler



def test_workspace_export_download_uses_authenticated_response_blob(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'id="export-workspace"' in html
    assert "complete JSON backup" in html
    assert 'fetch("/v1/workspace/export",{method:"GET",headers,credentials:"same-origin",cache:"no-store"})' in script
    assert "const responseBlob=await response.blob();" in script
    assert 'JSON.stringify(exported,null,2)' not in script
    assert '$("#export-workspace").addEventListener("click",()=>downloadWorkspaceExport());' in script
    assert 'link.download="humanity-os-workspace-export.json"' in script
    assert 'notify("Workspace backup downloaded.")' in script
    assert "URL.revokeObjectURL(url)" in script


def test_workspace_export_download_preserves_response_body_bytes(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'id="export-workspace"' in html
    assert "complete JSON backup" in html
    assert 'fetch("/v1/workspace/export",{method:"GET",headers,credentials:"same-origin",cache:"no-store"})' in script
    assert 'const responseBlob=await response.blob();' in script
    assert 'JSON.stringify(exported,null,2)' not in script
    assert '$("#export-workspace").addEventListener("click",()=>downloadWorkspaceExport());' in script
    assert 'link.download="humanity-os-workspace-export.json"' in script
    assert 'notify("Workspace backup downloaded.")' in script
    assert "URL.revokeObjectURL(url)" in script
    assert 'headers.set("X-Humanity-Workspace",selectedWorkspaceId)' in script
    assert 'credentials:"same-origin"' in script
    assert 'cache:"no-store"' in script


def test_password_fields_have_stable_accessible_visibility_toggle_controls(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    password_fields = [
        "password",
        "invite-password",
        "current-password",
        "new-password",
        "confirm-new-password",
    ]
    for field_id in password_fields:
        assert f'id="{field_id}"' in html
    assert "function installPasswordVisibilityControls()" in script
    assert 'button.setAttribute("aria-controls",input.id)' in script
    assert 'button.setAttribute("aria-label","Password visibility")' in script
    assert 'button.setAttribute("aria-pressed","false")' in script
    assert 'button.setAttribute("aria-pressed",String(reveal))' in script
    assert 'element("button","button button-quiet password-visibility-toggle","Password visibility")' in script
    assert 'input.type=reveal?"text":"password"' in script
    assert 'button.type="button"' in script
    assert 'button.setAttribute("aria-label",reveal?' not in script


def test_notes_can_export_all_filtered_pages_as_markdown_without_mutation(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'id="export-notes"' in html
    assert "async function exportNotesAsMarkdown()" in script
    assert 'api("/v1/knowledge?"+params.toString())' in script
    assert 'params.set("q",query)' in script
    assert "seenCursors.has(nextCursor)" in script
    assert "if(pages>=10000)" in script
    assert script.index("if(pages>=10000)") < script.index("const result=await api")
    assert "selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch" in script
    assert "function setSelectedWorkspaceId(workspaceId)" in script
    assert "setSelectedWorkspaceId($(\"#workspace-choice\").value)" in script
    assert "setSelectedWorkspaceId(null)" in script
    assert 'new Blob([markdown],{type:"text/markdown;charset=utf-8"})' in script
    assert 'link.download="humanity-os-notes-"+new Date().toISOString().slice(0,10)+".md"' in script
    assert "Notes Markdown export downloaded (" in script
    assert '$("#export-notes").addEventListener("click",()=>exportNotesAsMarkdown())' in script
    browser_audit = (Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs").read_text()
    assert "async function verifyNotesBulkExport()" in browser_audit
    assert 'requests[1].cursor !== "cursor-page-two"' in browser_audit
    assert "repeated cursor" in browser_audit
    assert "response was invalid" in browser_audit
    assert "Notes page unavailable" in browser_audit
    assert "Workspace changed during export." in browser_audit


def test_notes_revision_history_has_local_search_over_loaded_snapshots(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'id="note-history-filter"' in html
    assert 'type="search"' in html
    assert 'id="note-history-count"' in html
    assert "latest 100 revisions already loaded" in html
    assert "let noteHistoryRevisions=[];" in script
    assert "function renderNoteHistory()" in script
    assert "revision.revision,revision.actor,revision.created_at,revision.change_reason,snapshot.title,snapshot.content" in script
    assert 'noteHistoryRevisions.filter(revision=>' in script
    assert 'noteHistoryRevisions.length?"No revisions match this filter.":"No revision history available."' in script
    assert 'api("/v1/knowledge/"+encodeURIComponent(recordId)+"/revisions?limit=100")' in script
    assert 'if(!Array.isArray(revisions))throw new Error("The revision history response was invalid.");' in script
    assert '$("#note-history-filter").addEventListener("input",renderNoteHistory);' in script


def test_note_history_ignores_out_of_order_responses_after_selection_changes(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    history_loader = script.split("async function openNoteHistory(recordId)", 1)[1].split(
        "function describeSourceLocator", 1
    )[0]
    assert "let notesHistoryLoadGeneration=0;" in script
    assert "function invalidateNoteHistory()" in script
    assert "if(list)list.replaceChildren();" in script
    assert 'invalidateNoteHistory();\n noteHistoryRecordId=recordId;\n const requestId=++notesHistoryLoadGeneration;' in history_loader
    assert "const requestId=++notesHistoryLoadGeneration;" in history_loader
    assert "const workspaceId=selectedWorkspaceId;" in history_loader
    assert "const workspaceEpoch=workspaceSelectionEpoch;" in history_loader
    assert "if(!isCurrent())return;" in history_loader
    assert "if(isCurrent()){" in history_loader
    assert "notesHistoryLoadGeneration+=1;" in script
    assert "invalidateNoteHistory();" in script
    browser_audit = (
        Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs"
    ).read_text(encoding="utf-8")
    assert "async function verifyNotesHistoryRace()" in browser_audit
    assert "async function verifyNotesHistoryFilter()" in browser_audit
    assert "await verifyNotesHistoryRace();" in browser_audit


def test_note_history_panel_stays_closable_while_revision_request_is_pending(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    history_loader = script.split("async function openNoteHistory(recordId)", 1)[1].split(
        "function describeSourceLocator", 1
    )[0]
    assert 'list.textContent="Loading revision history...";' in history_loader
    assert 'count.textContent="Loading revisions...";' in history_loader
    assert 'panel.classList.remove("hidden");' in history_loader
    assert 'panel.scrollIntoView({behavior:"auto",block:"start"});' in history_loader
    assert 'if(isCurrent()){' in history_loader
    assert 'list.textContent="Could not load revision history.";}' in history_loader


def test_note_revision_restore_uses_current_history_context_and_preserves_immutable_history(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    restore = script.split("async function restoreNoteRevision(", 1)[1].split(
        "function renderNoteHistory", 1
    )[0]
    assert 'actionButton("Restore this revision",()=>restoreNoteRevision(recordId,revision,requestId,workspaceId,workspaceEpoch))' in script
    assert "requestId===notesHistoryLoadGeneration" in restore
    assert "noteHistoryRecordId===recordId" in restore
    assert "selectedWorkspaceId===workspaceId" in restore
    assert "workspaceSelectionEpoch===workspaceEpoch" in restore
    assert "noteRevisionRestoreInFlight" in restore
    assert 'method:"PUT",body:JSON.stringify({kind:snapshot.kind,title:snapshot.title,content:snapshot.content,visibility:snapshot.visibility})' in restore
    assert "This creates a new revision; existing history is preserved." in restore
    assert "This revision does not contain a complete restorable snapshot." in restore
    assert "Revision restored as a new immutable revision." in restore


def test_overview_shows_recent_documents_and_agent_runs_with_workspace_race_guards(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/")
    script = client.get("/static/app.js").text

    assert 'id="overview-documents"' in home.text
    assert 'id="overview-agent-runs"' in home.text
    assert 'data-open-tab="documents"' in home.text
    assert 'data-open-tab="agents"' in home.text
    assert "overviewDocumentsLoadGeneration" in script
    assert "overviewAgentRunsLoadGeneration" in script
    assert 'renderList($("#overview-documents"),items.slice(0,4),"No documents yet."' in script
    assert 'renderList($("#overview-agent-runs"),agentRunItems.slice(0,4),"No agent runs yet."' in script
    assert "workspaceSelectionEpoch!==workspaceEpoch)return;" in script
    assert "if(requestId===overviewAgentRunsLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch)" in script
    assert "workspaceSelectionEpoch+=1;agentRunItems=[];" in script
    assert 'invalidateNoteHistory();overviewDocumentsLoadGeneration+=1;overviewAgentRunsLoadGeneration+=1;documentSourceLoadGeneration+=1;clearDocumentSourceViewer();' in script
    assert 'setActiveWorkspaceTab("documents");openDocumentSource(doc.id);' in script



def test_document_library_filters_loaded_documents_by_filename_and_type(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert 'id="document-library-query"' in html
    assert 'id="document-library-type"' in html
    assert 'id="document-library-sort"' in html
    assert '<option value="name-asc">Name A–Z</option>' in html
    assert '<option value="name-desc">Name Z–A</option>' in html
    assert '<option value="text-desc">Most text first</option>' in html
    assert '<option value="pdf">PDF</option>' in html
    assert '<option value="docx">DOCX</option>' in html
    assert '<option value="text">TXT / Markdown</option>' in html
    assert 'id="document-library-count"' in html
    assert "function renderDocumentLibrary()" in script
    assert "function getFilteredDocumentLibraryItems()" in script
    assert "function csvDocumentCell(value)" in script
    assert "exportDocumentLibraryCsv()" in script
    assert 'id="export-document-library"' in html
    assert "documentLibraryItems.filter" in script
    assert '$("#document-library-query").addEventListener("input"' in script
    assert '$("#document-library-type").addEventListener("change"' in script
    assert '$("#document-library-sort").addEventListener("change",renderDocumentLibrary)' in script
    assert 'if(sort==="name-asc")filtered.sort(byName)' in script
    assert 'else if(sort==="text-desc")filtered.sort' in script
    assert "up to 50 most recent" not in script
    assert "documentPageCursorStack" in script
    assert 'params.set("cursor",cursor)' in script
    assert 'id="document-library-prev"' in html
    assert 'id="document-library-next"' in html
    assert 'id="document-library-page"' in html
    assert 'documentPageCursorStack=[null];documentNextCursor=null;' in script
    browser_audit = (
        Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs"
    ).read_text(encoding="utf-8")
    assert "async function verifyDocumentLibraryFilters()" in browser_audit
    assert "await verifyDocumentLibraryFilters();" in browser_audit


def test_document_source_viewer_is_cleared_and_pending_loads_invalidated_on_workspace_change(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert "let documentSourceLoadGeneration=0;" in script
    assert "function clearDocumentSourceViewer()" in script
    assert 'documentSourceLoadGeneration+=1;clearDocumentSourceViewer();' in script
    assert "const workspaceId=selectedWorkspaceId;" in script
    assert "const workspaceEpoch=workspaceSelectionEpoch;" in script
    assert "requestId===documentSourceLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch" in script
    assert "if(!isCurrent())return;" in script
    assert "if(isCurrent())notify(error.message,true);" in script
    browser_audit = (
        Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs"
    ).read_text(encoding="utf-8")
    assert "async function verifyDocumentSourceWorkspaceInvalidation()" in browser_audit
    assert "await verifyDocumentSourceWorkspaceInvalidation();" in browser_audit



def test_original_binary_source_has_explicit_workspace_scoped_download_action(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/")
    script = client.get("/static/app.js").text
    browser_audit = (Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs").read_text()

    assert 'id="download-original-source"' in home.text
    assert 'id="open-original-source"' in home.text
    assert "async function downloadOriginalDocumentSource(documentId,filename)" in script
    assert 'downloadButton.classList.toggle("hidden",!source.parser)' in script
    assert 'downloadButton.onclick=()=>downloadOriginalDocumentSource(documentId,doc.filename)' in script
    assert 'headers.set("X-Humanity-Workspace",workspaceId)' in script
    assert 'credentials:"same-origin",cache:"no-store"' in script
    assert 'const blob=await response.blob();' in script
    assert "workspaceSelectionEpoch!==workspaceEpoch)return;" in script
    assert "let authSessionGeneration = 0;" in script
    assert 'function invalidateAuthSession(){authSessionGeneration+=1;invalidateDocumentSearches();const downloadButton=$("#download-original-source");if(downloadButton)downloadButton.disabled=false;}' in script
    assert "const sessionGeneration=authSessionGeneration;" in script
    assert "authSessionGeneration!==sessionGeneration" in script
    assert 'logoutButton.addEventListener("click",async()=>{invalidateAuthSession();try{await api("/auth/logout"' in script
    assert '$("#member-access-signout").addEventListener("click",async()=>{invalidateAuthSession();try{await api("/auth/logout"' in script
    assert 'invalidateAuthSession();\n  await api("/auth/password"' in script
    assert "link.download=safeFilename;" in script
    assert "URL.revokeObjectURL(url)" in script
    assert "async function verifyOriginalSourceDownload()" in browser_audit
    assert "download.createReadStream()" in browser_audit
    assert "Buffer.concat(chunks).equals(payload)" in browser_audit
    assert "async function verifyOriginalSourceDownloadSignOut()" in browser_audit


def test_document_source_viewer_can_copy_a_stable_document_reference(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/")
    script = client.get("/static/app.js").text

    assert 'id="copy-document-reference"' in home.text
    assert 'copyReferenceButton.onclick=()=>copyDocumentReference(doc)' in script
    assert "async function copyDocumentReference(doc)" in script
    assert '"HUMANITY OS document reference"' in script
    assert '"Document ID: "+singleLine(doc.id)' in script
    assert '"SHA-256: "+singleLine(doc.content_hash)' in script
    assert "navigator.clipboard.writeText(reference)" in script
    assert 'notify("Document reference copied.")' in script
    assert 'Clipboard access is unavailable in this browser context.' in script

def test_extracted_document_text_download_rejects_incomplete_or_untrusted_chunks(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/")
    script = client.get("/static/app.js").text
    browser_audit = (
        Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs"
    ).read_text(encoding="utf-8")

    assert 'id="download-extracted-text"' in home.text
    assert 'extractedButton.onclick=()=>downloadExtractedDocumentText(doc)' in script
    assert "async function downloadExtractedDocumentText(doc)" in script
    assert "expectedChunks!==chunks.length" in script
    assert '!/^[0-9a-f]{64}$/i.test(expectedHash)' in script
    assert "Overlapping document chunks disagree; download was stopped." in script
    assert "Document chunks do not reconstruct the complete extracted text." in script
    assert 'crypto.subtle.digest("SHA-256"' in script
    assert "authSessionGeneration!==sessionGeneration" in script
    assert "workspaceSelectionEpoch!==workspaceEpoch" in script
    assert "async function verifyExtractedTextDownload()" in browser_audit
    assert "Multi-chunk astral-Unicode reconstruction changed the exact UTF-8 bytes." in browser_audit
    assert "Conflicting overlapping chunks emitted a download." in browser_audit
    assert "A hash mismatch emitted a download." in browser_audit



def test_document_search_and_context_ignore_stale_workspace_responses(tmp_path):
    from pathlib import Path

    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    browser_audit = (
        Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs"
    ).read_text(encoding="utf-8")

    assert "let documentSearchLoadGeneration=0;let documentContextLoadGeneration=0;" in script
    assert "function invalidateDocumentSearches()" in script
    assert "documentSearchLoadGeneration+=1;documentContextLoadGeneration+=1;" in script
    assert "authSessionGeneration===sessionGeneration" in script
    assert "workspaceSelectionEpoch===workspaceEpoch" in script
    assert 'if(!isCurrent())return;' in script
    assert 'if(isCurrent())notify(error.message,true);' in script
    assert '$("#document-query").addEventListener("input",invalidateDocumentSearches);' in script
    assert "async function verifyDocumentSearchWorkspaceInvalidation()" in browser_audit
    assert "delayed private results cannot repopulate after sign-out" in browser_audit
    assert "Changing the document-search query did not immediately clear prior results." in browser_audit
    assert "A delayed document-search response restored results for an older query." in browser_audit
    assert "Changing the context query did not immediately clear prior prepared context." in browser_audit
    assert "A delayed context response restored content for an older query." in browser_audit
    assert "await verifyDocumentSearchWorkspaceInvalidation();" in browser_audit
    assert "let documentAnswerLoadGeneration=0;" in script
    assert "documentAnswerLoadGeneration+=1;" in script
    assert 'const answerResults=$("#answer-results");' in script
    assert 'if(consent)consent.checked=false;' in script
    assert "const requestId=++documentAnswerLoadGeneration;" in script
    assert "authSessionGeneration===sessionGeneration" in script
    assert "workspaceSelectionEpoch===workspaceEpoch" in script
    assert "if(!isCurrent())return;" in script
    assert "if(isCurrent())notify(error.message,true);" in script
    assert "await verifyDocumentAnswerInvalidation();" in browser_audit
    assert "STALE GROUNDED ANSWER" in browser_audit
    assert "STALE GROUNDED ANSWER" in browser_audit
    assert "STALE WORKSPACE SEARCH RESULT" in browser_audit
    assert "A delayed document-search response restored content after workspace selection changed." in browser_audit
    assert "no alternate workspace membership available" in browser_audit
    assert "workspace-switch race NOT EXERCISED" in browser_audit
    assert "an actual workspace switch" in browser_audit



def test_documents_search_shortcut_opens_documents_and_respects_editable_context(tmp_path):
    from pathlib import Path

    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text

    assert "function handleDocumentsSearchShortcut(event)" in script
    assert 'if(!csrfToken||workspaceView.classList.contains("hidden"))return;' in script
    assert "event.defaultPrevented||event.isComposing||event.repeat" in script
    assert 'event.shiftKey||event.altKey||event.key.toLowerCase()!=="k"' in script
    assert 'const search=$("#document-query");' in script
    assert 'document.querySelector(\'[data-tab="documents"]\').click();' in script
    assert "search.focus();" in script
    assert "search.select();" in script
    assert 'document.addEventListener("keydown",handleDocumentsSearchShortcut);' in script
    browser_audit = (Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs").read_text(encoding="utf-8")
    assert "async function verifyDocumentsSearchShortcut()" in browser_audit
    assert "await verifyDocumentsSearchShortcut();" in browser_audit
    assert "without submitting" in browser_audit


def test_grounded_answer_can_be_copied_with_source_references(tmp_path):
    from pathlib import Path

    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    browser_audit = (
        Path(__file__).resolve().parents[1] / "scripts" / "accessibility_audit.mjs"
    ).read_text(encoding="utf-8")

    assert 'actionButton("Copy answer with citations",()=>copyGroundedAnswer(result,query))' in script
    assert 'actionButton("Download answer Markdown",()=>downloadGroundedAnswer(result,query))' in script
    assert "function groundedAnswerMarkdown(result,query)" in script
    assert "function downloadGroundedAnswer(result,query)" in script
    assert 'type:"text/markdown;charset=utf-8"' in script
    assert "async function copyGroundedAnswer(result,query)" in script
    assert '"# HUMANITY OS grounded answer"' in script
    assert '"Query: "+singleLine(query)' in script
    assert '"Provider: "+singleLine(result.provider)' in script
    assert '"Model: "+singleLine(result.model)' in script
    assert "const markdownCell=value=>singleLine(value)" in script
    assert "markdownCell(source.citation_id)" in script
    assert "markdownCell(source.filename)" in script
    assert "markdownCell(source.document_id)" in script
    assert "markdownCell(source.chunk_id)" in script
    assert "navigator.clipboard.writeText(groundedAnswerMarkdown(result,query))" in script
    assert "Grounded answer and source references copied." in script
    assert "Clipboard access is unavailable in this browser context." in script
    assert "async function verifyGroundedAnswerClipboard()" in browser_audit
    assert "await verifyGroundedAnswerClipboard();" in browser_audit
    assert "Grounded answer download did not use a safe Markdown filename." in browser_audit
    assert "Downloaded grounded answer omitted its answer or escaped source citations." in browser_audit



def test_agent_run_history_filters_only_loaded_records_without_extra_requests(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/")
    script = client.get("/static/app.js").text

    assert 'id="agent-run-limit"' in home.text
    assert '<option value="30" selected>30</option><option value="50">50</option><option value="100">100</option>' in home.text
    assert 'id="agent-run-query"' in home.text
    assert 'id="agent-run-status-filter"' in home.text
    assert 'id="agent-run-profile-filter"' in home.text
    assert 'id="agent-run-date-from"' in home.text
    assert 'id="agent-run-date-to"' in home.text
    assert 'id="agent-run-count"' in home.text
    assert 'id="agent-run-clear-filters"' in home.text
    assert 'const hasFilters=status!=="all"||profile!=="all"||query!==""||from!==""||to!==""||$("#agent-run-sort").value!=="recent";' in script
    assert 'const dateMatch=typeof run.started_at==="string"?/^(\\d{4})-(\\d{2})-(\\d{2})(?:T|$)/.exec(run.started_at):null;' in script
    assert 'const runDate=dateMatch?dateMatch[1]+"-"+dateMatch[2]+"-"+dateMatch[3]:"";' in script
    assert 'validRunDate=Number.isFinite(parsedRunDate)&&new Date(parsedRunDate).toISOString().slice(0,10)===runDate' in script
    assert "From date must be on or before Through date." in script
    assert """const emptyMessage=from&&to&&from>to?"From date must be on or before Through date.":agentRunItems.length===0?"No agent runs yet.":"No agent runs match these filters.";""" in script
    assert '$("#agent-run-clear-filters").addEventListener("click"' in script
    assert '$("#agent-run-query").value="";' in script

    assert "let agentRunItems=[];" in script
    assert "let agentRunLoadedLimit=30;" in script
    assert "function renderAgentRuns()" in script
    assert "agentRunItems.filter" in script
    assert 'params.set("cursor"' not in script[script.index("async function loadAgentRuns") : script.index("let proposalCursorStack")]
    assert '$("#agent-run-query").addEventListener("input",renderAgentRuns);' in script
    assert '$("#agent-run-status-filter").addEventListener("change",renderAgentRuns);' in script
    assert '$("#agent-run-profile-filter").addEventListener("change",renderAgentRuns);' in script
    assert 'latest "+$("#agent-run-limit").value+"' in script
    assert 'workspaceSelectionEpoch+=1;agentRunItems=[];' in script
    workspace_reset = script[script.index('workspaceSelectionEpoch+=1;agentRunItems=[];'):script.index('workspaceSelectionEpoch+=1;agentRunItems=[];')+500]
    assert '$("#agent-run-limit").value="30";' in workspace_reset
    assert "agentRunLoadedLimit=30;" in workspace_reset
    assert 'const limit=$("#agent-run-limit").value;const loadStatus=$("#agent-run-load-status");loadStatus.textContent="Loading recent agent runs…";let result;try{result=await api("/v1/agents/runs?limit="+encodeURIComponent(limit));}' in script
    assert '$("#agent-run-limit").value=String(agentRunLoadedLimit);renderAgentRuns();throw error;' in script
    assert "agentRunLoadedLimit=Number(limit);" in script
    assert '$("#agent-run-limit").addEventListener("change",()=>loadAgentRuns().catch(error=>notify(error.message,true)));' in script
    signout = script.split("function setSignedIn", 1)[1].split("function handleNotesSearchShortcut", 1)[0]
    assert '$("#agent-run-limit").value="30";' in signout
    assert "agentRunLoadedLimit=30;" in signout



def test_grounded_answer_citations_can_be_copied_individually(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text

    answer_handler = script[script.index('$("#answer-form").addEventListener("submit"') : script.index('$("#close-source-view").addEventListener("click"')]
    assert 'row.append(actionButton("Copy citation",()=>copyGroundedCitation(source)))' in answer_handler

    assert 'actionButton("Copy citation",()=>copyGroundedCitation(source))' in script
    assert "async function copyGroundedCitation(source)" in script
    assert r'const singleLine=value=>String(value??"").replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g," ").trim()||"Not recorded";' in script
    assert 'const citation="["+singleLine(source.citation_id)+"] "+singleLine(source.filename)+' in script
    assert 'await navigator.clipboard.writeText(citation)' in script
    assert "Source citation copied." in script
    assert "No source citation is available to copy." in script
    assert "Clipboard access is unavailable in this browser context." in script


def test_agent_run_history_exports_only_filtered_loaded_metadata_as_safe_csv(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/").text
    script = client.get("/static/app.js").text

    assert 'id="export-agent-runs"' in home
    assert 'id="export-agent-runs" class="button button-secondary" type="button" disabled' in home
    assert "function getFilteredAgentRuns()" in script
    assert r'''if(/^[\s]*[=+\-@\t\r]/.test(text))text="'"+text;''' in script
    assert r'''const csv="\uFEFF"+rows.map(row=>row.map(csvAgentRunCell).join(",")).join("\r\n")+"\r\n";''' in script
    assert "function csvAgentRunCell(value)" in script
    assert "function exportAgentRunsCsv()" in script
    assert 'const columns=["id","agent_id","tool_name","status","started_at","error_code"];' in script
    assert 'const filtered=getFilteredAgentRuns();' in script
    assert 'const filtered=getFilteredAgentRuns();' in script[script.index("function renderAgentRuns()") : script.index("async function loadAgentRuns()")]
    assert 'rows.map(row=>row.map(csvAgentRunCell).join(","))' in script
    assert 'new Blob([csv],{type:"text/csv;charset=utf-8"})' in script
    assert 'link.download="humanity-os-agent-runs-"+new Date().toISOString().slice(0,10)+".csv";' in script
    assert '$("#export-agent-runs").addEventListener("click",exportAgentRunsCsv);' in script
    assert "arguments" not in script[script.index("function exportAgentRunsCsv()") : script.index("async function loadAgentRuns()")]
    assert "result" not in script[script.index("function exportAgentRunsCsv()") : script.index("function renderAgentRuns()")]
    assert "api(" not in script[script.index("function exportAgentRunsCsv()") : script.index("function renderAgentRuns()")]
    assert '$("#export-agent-runs").disabled=filtered.length===0;' in script


def test_agent_run_history_exports_filtered_metadata_as_safe_json(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/").text
    script = client.get("/static/app.js").text

    assert 'id="export-agent-runs-json"' in home
    assert 'id="export-agent-runs-json" class="button button-secondary" type="button" disabled' in home
    assert "function exportAgentRunsJson()" in script
    export = script[script.index("function exportAgentRunsJson()") : script.index("function renderAgentRuns()")]
    assert 'const columns=["id","agent_id","tool_name","status","started_at","error_code"];' in export
    assert "getFilteredAgentRuns()" in export
    assert "Object.fromEntries(columns.map(key=>[key,run[key]??null]))" in export
    assert 'JSON.stringify(records,null,2)' in export
    assert 'new Blob([json],{type:"application/json;charset=utf-8"})' in export
    assert 'link.download="humanity-os-agent-runs-"+new Date().toISOString().slice(0,10)+".json";' in export
    assert "arguments" not in export
    assert "result" not in export
    assert "trace" not in export
    assert "session" not in export
    assert "api(" not in export
    assert '$("#export-agent-runs-json").addEventListener("click",exportAgentRunsJson);' in script
    assert '$("#export-agent-runs-json").disabled=filtered.length===0;' in script


def test_agent_run_history_date_filters_are_bounded_to_loaded_records(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/").text
    script = client.get("/static/app.js").text

    assert 'id="agent-run-date-from" type="date"' in home
    assert 'id="agent-run-date-to" type="date"' in home
    filtered = script[script.index("function getFilteredAgentRuns()") : script.index("function csvAgentRunCell")]
    assert 'const from=$("#agent-run-date-from").value;' in filtered
    assert 'const to=$("#agent-run-date-to").value;' in filtered
    assert 'runDate<from' in filtered
    assert 'runDate>to' in filtered
    assert 'if((from||to)&&(!validRunDate' in filtered
    assert 'const runDate=dateMatch?dateMatch[1]+"-"+dateMatch[2]+"-"+dateMatch[3]:"";' in filtered
    assert 'validRunDate=Number.isFinite(parsedRunDate)&&new Date(parsedRunDate).toISOString().slice(0,10)===runDate' in filtered
    render = script[script.index("function renderAgentRuns()") : script.index("async function loadAgentRuns()")]
    assert 'from!==""||to!==""' in render
    assert '$( "#agent-run-date-from" ).addEventListener' not in script
    assert '$("#agent-run-date-from").addEventListener("change",renderAgentRuns);' in script
    assert '$("#agent-run-date-to").addEventListener("change",renderAgentRuns);' in script

    workspace_reset = script[script.index("function setSelectedWorkspaceId") : script.index("let statusTimeout")]
    assert '$("#agent-run-date-from").value="";' in workspace_reset
    assert '$("#agent-run-date-to").value="";' in workspace_reset



def test_agent_run_history_sort_is_local_and_applies_to_exports_and_reset(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text

    assert 'id="agent-run-sort"' in html
    assert 'option value="recent">Newest first' in html
    assert 'option value="oldest">Oldest first' in html
    assert 'option value="profile">Profile A–Z' in html
    assert 'option value="status">Status A–Z' in html
    filter_function = script.split("function getFilteredAgentRuns()", 1)[1].split("function csvAgentRunCell", 1)[0]
    assert 'const sort=$("#agent-run-sort").value' in filter_function
    assert 'filtered.sort(byNewest)' in filter_function
    assert 'filtered.sort((left,right)=>byNewest(right,left))' in filter_function
    assert 'filtered.sort((left,right)=>byText(left.agent_id,right.agent_id)||byNewest(left,right))' in filter_function
    assert 'filtered.sort((left,right)=>byText(left.status,right.status)||byNewest(left,right))' in filter_function
    assert '$("#agent-run-sort").addEventListener("change",renderAgentRuns)' in script
    assert '$("#agent-run-sort").value="recent";' in script
    assert 'const items=getFilteredAgentRuns();' in script
    assert 'const hasFilters=status!=="all"||profile!=="all"||query!==""||from!==""||to!==""||$("#agent-run-sort").value!=="recent";' in script


def test_agent_run_history_exposes_loading_success_and_retryable_failure_status(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/").text
    script = client.get("/static/app.js").text

    assert 'id="agent-run-load-status" class="hint" role="status" aria-live="polite"' in home
    load = script[script.index("async function loadAgentRuns()") : script.index("let proposalCursorStack")]
    assert 'loadStatus.textContent="Loading recent agent runs…";' in load
    assert 'loadStatus.textContent="Could not load agent run history. Previously loaded records are unchanged. Use Refresh to try again."; ' .strip() in load
    assert 'loadStatus.textContent="Loaded "+agentRunItems.length+" recent agent run(s).";' in load
    assert "requestId===overviewAgentRunsLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch" in load
    assert '$("#refresh-agents").addEventListener("click",()=>loadAgentRuns().catch(error=>notify(error.message,true)));' in script
