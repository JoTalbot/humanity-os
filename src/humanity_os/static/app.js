(() => {
"use strict";
let csrfToken = null;
let authSessionGeneration = 0;
let documentSearchLoadGeneration=0;let documentContextLoadGeneration=0;let documentAnswerLoadGeneration=0;
function invalidateAuthSession(){authSessionGeneration+=1;invalidateDocumentSearches();const downloadButton=$("#download-original-source");if(downloadButton)downloadButton.disabled=false;}
let selectedWorkspaceId = null;
let agentRunItems=[];
let agentRunLoadedLimit=30;
let workspaceSelectionEpoch = 0;
let notesHistoryLoadGeneration=0;let overviewDocumentsLoadGeneration=0;let overviewAgentRunsLoadGeneration=0;let documentSourceLoadGeneration=0;
function setSelectedWorkspaceId(workspaceId){selectedWorkspaceId=workspaceId;workspaceSelectionEpoch+=1;agentRunItems=[];$("#agent-run-query").value="";$("#agent-run-status-filter").value="all";$("#agent-run-profile-filter").value="all";$("#agent-run-date-from").value="";$("#agent-run-date-to").value="";$("#agent-run-sort").value="recent";$("#agent-run-limit").value="30";agentRunLoadedLimit=30;renderAgentRuns();invalidateNoteHistory();overviewDocumentsLoadGeneration+=1;overviewAgentRunsLoadGeneration+=1;documentSourceLoadGeneration+=1;clearDocumentSourceViewer();invalidateDocumentSearches();notesPageItems=[];$("#note-sort").value="recent";renderNotesPage();documentLibraryItems=[];documentPageCursorStack=[null];documentNextCursor=null;$("#document-library-query").value="";$("#document-library-type").value="all";$("#document-library-sort").value="recent";renderDocumentLibrary();renderList($("#overview-documents"),[],"No documents yet.",()=>null);renderList($("#overview-agent-runs"),[],"No agent runs yet.",()=>null);}
let statusTimeout = null;
const $ = (selector) => document.querySelector(selector);
const loginView = $("#login-view");
const workspaceView = $("#workspace-view");
const logoutButton = $("#logout-button");
const statusBox = $("#status-message");
function notify(message,isError=false){statusBox.textContent=message;statusBox.dataset.error=String(isError);statusBox.classList.add("visible");window.clearTimeout(statusTimeout);statusTimeout=window.setTimeout(()=>statusBox.classList.remove("visible"),4200);}
async function api(path,options={}){
 const method=(options.method||"GET").toUpperCase();const headers=new Headers(options.headers||{});
 if(options.body!==undefined&&!(options.body instanceof Blob))headers.set("Content-Type","application/json");
 if(selectedWorkspaceId)headers.set("X-Humanity-Workspace",selectedWorkspaceId);
 if(!["GET","HEAD","OPTIONS"].includes(method)&&csrfToken)headers.set("X-CSRF-Token",csrfToken);
 const response=await fetch(path,{...options,method,headers,credentials:"same-origin",cache:"no-store"});
 const raw=await response.text();let data=null;try{data=raw?JSON.parse(raw):null;}catch{data=raw;}
 if(!response.ok){const detail=data&&typeof data==="object"?data.detail:null;throw new Error(detail||"Request failed ("+response.status+")");}
 return data;
}
function setSignedIn(signedIn){loginView.classList.toggle("hidden",signedIn);workspaceView.classList.toggle("hidden",!signedIn);logoutButton.classList.toggle("hidden",!signedIn);$("#connection-state").textContent=signedIn?"Session active · local":"Local workspace";if(!signedIn){invalidateAuthSession();agentRunItems=[];$("#agent-run-query").value="";$("#agent-run-status-filter").value="all";$("#agent-run-profile-filter").value="all";$("#agent-run-date-from").value="";$("#agent-run-date-to").value="";$("#agent-run-sort").value="recent";$("#agent-run-limit").value="30";agentRunLoadedLimit=30;renderAgentRuns();overviewDocumentsLoadGeneration+=1;overviewAgentRunsLoadGeneration+=1;renderList($("#overview-documents"),[],"No documents yet.",()=>null);renderList($("#overview-agent-runs"),[],"No agent runs yet.",()=>null);}}
function handleNotesSearchShortcut(event){
 if(!csrfToken||workspaceView.classList.contains("hidden"))return;
 if(event.defaultPrevented||event.isComposing||event.repeat)return;
 if(!(event.ctrlKey||event.metaKey)||event.shiftKey||event.altKey||event.key.toLowerCase()!=="k")return;
 const target=event.target;
 const editing=target instanceof HTMLElement&&(target.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
 if(editing)return;
 event.preventDefault();
 const search=$("#note-search");
 if($("#tab-notes").classList.contains("hidden"))document.querySelector('[data-tab="notes"]').click();
 search.focus();
 search.select();
}
document.addEventListener("keydown",handleNotesSearchShortcut);

function handleDocumentsSearchShortcut(event){
 if(!csrfToken||workspaceView.classList.contains("hidden"))return;
 if(event.defaultPrevented||event.isComposing||event.repeat)return;
 if(!(event.ctrlKey||event.metaKey)||!event.shiftKey||event.altKey||event.key.toLowerCase()!=="k")return;
 const target=event.target;
 const editing=target instanceof HTMLElement&&(target.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
 if(editing)return;
 event.preventDefault();
 const search=$("#document-query");
 if($("#tab-documents").classList.contains("hidden"))document.querySelector('[data-tab="documents"]').click();
 search.focus();
 search.select();
}
document.addEventListener("keydown",handleDocumentsSearchShortcut);
function element(tag,className,text){const node=document.createElement(tag);if(className)node.className=className;if(text!==undefined)node.textContent=text;return node;}
function itemCard(title,copy,meta){const card=element("article","item");card.append(element("h4","item-title",title||"Untitled"));if(copy)card.append(element("p","item-copy",copy));if(meta)card.append(element("div","item-meta",meta));return card;}
function actionButton(label,action,danger=false){const button=element("button","button "+(danger?"button-danger":"button-secondary"),label);button.type="button";button.addEventListener("click",action);return button;}
function clearDocumentSourceViewer(){const viewer=$("#document-source-view");if(viewer)viewer.classList.add("hidden");const title=$("#source-view-title");if(title)title.textContent="";const meta=$("#source-view-meta");if(meta)meta.textContent="";const chunks=$("#document-source-chunks");if(chunks)chunks.replaceChildren();const extracted=$("#download-extracted-text");if(extracted){extracted.classList.add("hidden");extracted.disabled=true;extracted.onclick=null;}}
function installPasswordVisibilityControls(){
 document.querySelectorAll('input[type="password"]').forEach((input,index)=>{
  if(!input.id)input.id="password-field-"+(index+1);
  const button=element("button","button button-quiet password-visibility-toggle","Password visibility");
  button.type="button";
  button.setAttribute("aria-controls",input.id);
  button.setAttribute("aria-label","Password visibility");
  button.setAttribute("aria-pressed","false");
  button.addEventListener("click",()=>{
   const reveal=input.type==="password";
   input.type=reveal?"text":"password";
   button.setAttribute("aria-pressed",String(reveal));
  });
  input.insertAdjacentElement("afterend",button);
 });
}
installPasswordVisibilityControls();
function renderList(target,items,emptyText,renderer){target.replaceChildren();if(!items.length){target.classList.add("empty-state");target.textContent=emptyText;return;}target.classList.remove("empty-state");for(const item of items)target.append(renderer(item));}
function invalidateDocumentSearches(){documentSearchLoadGeneration+=1;documentContextLoadGeneration+=1;documentAnswerLoadGeneration+=1;const searchResults=$("#document-results");if(searchResults){searchResults.replaceChildren();searchResults.classList.add("empty-state");searchResults.textContent="Search results include exact document and chunk references.";}const contextResults=$("#context-results");if(contextResults){contextResults.replaceChildren();contextResults.classList.add("empty-state");contextResults.textContent="Prepared context stays local and includes source citations.";}const answerResults=$("#answer-results");if(answerResults){answerResults.replaceChildren();answerResults.classList.add("empty-state");answerResults.textContent="No answer generated. Local context preparation never calls a model.";}const consent=$("#provider-consent");if(consent)consent.checked=false;}
async function copyNoteContent(note){try{if(!navigator.clipboard||typeof navigator.clipboard.writeText!=="function")throw new Error("Clipboard access is unavailable in this browser context.");await navigator.clipboard.writeText((note.title||"Untitled")+"\n\n"+note.content);notify("Note copied.");}catch(error){notify(error.message||"Could not copy note.",true);}}
async function downloadWorkspaceExport(){
 try{
  const headers=new Headers();
  if(selectedWorkspaceId)headers.set("X-Humanity-Workspace",selectedWorkspaceId);
  const response=await fetch("/v1/workspace/export",{method:"GET",headers,credentials:"same-origin",cache:"no-store"});
  if(!response.ok){
   const raw=await response.text();let data=null;
   try{data=raw?JSON.parse(raw):null;}catch{data=raw;}
   const detail=data&&typeof data==="object"?data.detail:null;
   throw new Error(detail||"Request failed ("+response.status+")");
  }
  const responseBlob=await response.blob();
  const blob=responseBlob.type?responseBlob:new Blob([responseBlob],{type:"application/json;charset=utf-8"});
  const url=URL.createObjectURL(blob);
  const link=document.createElement("a");
  link.href=url;
  link.download="humanity-os-workspace-export.json";
  link.hidden=true;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  notify("Workspace backup downloaded.");
 }catch(error){notify(error.message||"Could not download workspace backup.",true);}
}
function downloadNoteRevisionAsMarkdown(revision){
 const snapshot=revision.snapshot||{};
 const title=snapshot.title||"Untitled";
 const filenameBase=title.normalize("NFKD").replace(/[\u0300-\u036f]/g,"").replace(/[^A-Za-z0-9._-]+/g,"-").replace(/^-+|-+$/g,"").slice(0,80)||"knowledge-note";
 const singleLine=value=>String(value??"").replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g," ").trim()||"Not recorded";
 const revisionNumber=Number(revision.revision);
 const safeRevision=Number.isSafeInteger(revisionNumber)&&revisionNumber>0?String(revisionNumber):"unknown";
 const markdown="# "+title+"\n\n"+
  "- Revision: "+singleLine(safeRevision)+"\n"+
  "- Actor: "+singleLine(revision.actor)+"\n"+
  "- Created: "+singleLine(revision.created_at)+"\n"+
  "- Change reason: "+singleLine(revision.change_reason)+"\n\n"+
  String(snapshot.content??"")+"\n";
 const blob=new Blob([markdown],{type:"text/markdown;charset=utf-8"});
 const url=URL.createObjectURL(blob);
 const link=document.createElement("a");
 link.href=url;
 link.download=filenameBase+"-revision-"+safeRevision+".md";
 link.hidden=true;
 document.body.append(link);
 link.click();
 link.remove();
 window.setTimeout(()=>URL.revokeObjectURL(url),1000);
 notify("Revision Markdown downloaded.");
}
function downloadNoteAsMarkdown(note){
 const title=note.title||"Untitled";
 const filenameBase=title.normalize("NFKD").replace(/[\u0300-\u036f]/g,"").replace(/[^A-Za-z0-9._-]+/g,"-").replace(/^-+|-+$/g,"").slice(0,80)||"knowledge-note";
 const markdown="# "+title+"\n\n"+note.content+"\n";
 const blob=new Blob([markdown],{type:"text/markdown;charset=utf-8"});
 const url=URL.createObjectURL(blob);
 const link=document.createElement("a");
 link.href=url;
 link.download=filenameBase+".md";
 link.hidden=true;
 document.body.append(link);
 link.click();
 link.remove();
 window.setTimeout(()=>URL.revokeObjectURL(url),1000);
 notify("Markdown note downloaded.");
}
async function exportNotesAsMarkdown(){
 const button=$("#export-notes");
 const query=$("#note-search").value.trim();
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const params=new URLSearchParams({limit:"30"});
 if(query)params.set("q",query);
 const notes=[];const seenCursors=new Set();let cursor=null;let pages=0;
 button.disabled=true;
 try{
  while(true){
   if(pages>=10000)throw new Error("Notes export exceeded the pagination safety limit.");
   if(selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch)throw new Error("Workspace changed during export. No file was downloaded; retry from the selected workspace.");
   if(cursor)params.set("cursor",cursor);else params.delete("cursor");
   const result=await api("/v1/knowledge?"+params.toString());
   if(selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch)throw new Error("Workspace changed during export. No file was downloaded; retry from the selected workspace.");
   if(!result||!Array.isArray(result.items))throw new Error("The notes export response was invalid.");
   notes.push(...result.items);
   const nextCursor=result.next_cursor||null;
   if(!nextCursor)break;
   if(seenCursors.has(nextCursor))throw new Error("Notes export stopped because pagination returned a repeated cursor.");
   seenCursors.add(nextCursor);cursor=nextCursor;pages+=1;
  }
  if(!notes.length)throw new Error("No notes match the current search.");
  const metadata=value=>String(value??"").replace(/[\r\n]+/g," ").trim();
  const sections=notes.map(note=>{
   const title=metadata(note.title)||"Untitled";
   const id=metadata(note.id);const kind=metadata(note.kind)||"unknown";
   const visibility=metadata(note.visibility)||"unknown";const revision=metadata(note.revision)||"unknown";
   const content=String(note.content??"");
   return "## "+title+"\n\n- ID: "+id+"\n- Kind: "+kind+"\n- Visibility: "+visibility+"\n- Revision: "+revision+"\n\n"+content+"\n";
  });
  const markdown="# HUMANITY ONE Notes export\n\n- Exported: "+new Date().toISOString()+"\n- Records: "+notes.length+"\n- Search: "+(query||"All notes")+"\n\n> This export may contain private workspace data. Store it securely.\n\n---\n\n"+sections.join("\n---\n\n");
  const blob=new Blob([markdown],{type:"text/markdown;charset=utf-8"});
  const url=URL.createObjectURL(blob);const link=document.createElement("a");
  link.href=url;link.download="humanity-os-notes-"+new Date().toISOString().slice(0,10)+".md";link.hidden=true;
  document.body.append(link);link.click();link.remove();window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  notify("Notes Markdown export downloaded ("+notes.length+" records).");
 }catch(error){notify(error.message||"Could not export notes.",true);}
 finally{button.disabled=false;}
}
let notesQuery=null;let notesCursorStack=[null];let notesNextCursor=null;let notesLoadGeneration=0;let notesPageItems=[];
function renderNotesPage(){
 const sort=$("#note-sort").value;
 const items=notesPageItems.slice();
 const byTitle=(a,b)=>String(a.title||"").localeCompare(String(b.title||""),undefined,{numeric:true,sensitivity:"base"});
 const byKind=(a,b)=>String(a.kind||"").localeCompare(String(b.kind||""),undefined,{numeric:true,sensitivity:"base"})||byTitle(a,b);
 if(sort==="title-asc")items.sort(byTitle);
 else if(sort==="title-desc")items.sort((a,b)=>byTitle(b,a));
 else if(sort==="kind-asc")items.sort(byKind);
 renderList($("#notes-list"),items,"No matching notes.",note=>{
  const card=itemCard(note.title,note.content,note.kind+" · "+note.visibility+" · revision "+note.revision+" · "+note.id);
  const actions=element("div","item-actions");
  actions.append(actionButton("Copy note",()=>copyNoteContent(note)));
  actions.append(actionButton("Download Markdown",()=>downloadNoteAsMarkdown(note)));
  actions.append(actionButton("Edit",()=>openNoteEditor(note)));
  actions.append(actionButton("History",()=>openNoteHistory(note.id)));
  actions.append(actionButton("Delete",async()=>{
   if(!window.confirm("Permanently delete this knowledge record? Its immutable revision history will be removed with it."))return;
   try{await api("/v1/knowledge/"+encodeURIComponent(note.id),{method:"DELETE"});invalidateNoteHistory();notify("Knowledge record deleted.");$("#note-editor").classList.add("hidden");$("#note-history-panel").classList.add("hidden");await loadNotes();}
   catch(error){notify(error.message,true);}
  },true));
  card.append(actions);
  return card;
 });
}
async function loadNotes(){
 const query=$("#note-search").value.trim();
 if(query!==notesQuery){notesQuery=query;notesCursorStack=[null];}
 const cursor=notesCursorStack[notesCursorStack.length-1];
 const page=notesCursorStack.length;
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const requestId=++notesLoadGeneration;
 const isCurrent=()=>requestId===notesLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&$("#note-search").value.trim()===query&&notesCursorStack.length===page&&notesCursorStack[page-1]===cursor;
 const params=new URLSearchParams({limit:"30"});
 if(query)params.set("q",query);
 if(cursor)params.set("cursor",cursor);
 let result;
 try{result=await api("/v1/knowledge?"+params.toString());}
 catch(error){if(isCurrent())throw error;return;}
 if(!isCurrent())return;
 const items=result.items||[];
 notesNextCursor=result.next_cursor||null;
 $("#note-count").textContent=items.length+" shown";
 $("#notes-page").textContent="Page "+page;
 $("#notes-prev").disabled=page===1;
 $("#notes-next").disabled=!notesNextCursor;
 notesPageItems=items;
 renderNotesPage();
 if(page===1)renderList($("#overview-notes"),items.slice(0,4),"No notes yet.",note=>itemCard(note.title,note.content.slice(0,160),note.kind+" · "+note.id));
}
function openNoteEditor(note){invalidateNoteHistory();$("#note-editor-title").textContent="Edit knowledge record";$("#note-edit-id").value=note.id;$("#note-edit-kind").value=note.kind;$("#note-edit-title").value=note.title;$("#note-edit-content").value=note.content;$("#note-edit-visibility").value=note.visibility;$("#note-editor").classList.remove("hidden");$("#note-history-panel").classList.add("hidden");$("#note-editor").scrollIntoView({behavior:"auto",block:"start"});$("#note-edit-title").focus();}
let noteHistoryRevisions=[];
let noteHistoryRecordId=null;
let noteRevisionRestoreInFlight=false;
function invalidateNoteHistory(){
 notesHistoryLoadGeneration+=1;
 noteHistoryRecordId=null;
 noteHistoryRevisions=[];
 const filter=$("#note-history-filter");
 if(filter)filter.value="";
 const list=$("#note-history-list");
 if(list)list.replaceChildren();
 const count=$("#note-history-count");
 if(count)count.textContent="";
 const panel=$("#note-history-panel");
 if(panel)panel.classList.add("hidden");
}
async function restoreNoteRevision(recordId,revision,requestId,workspaceId,workspaceEpoch){
 const isCurrent=()=>requestId===notesHistoryLoadGeneration&&noteHistoryRecordId===recordId&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&!$("#note-history-panel").classList.contains("hidden");
 if(!isCurrent()){notify("Revision history is no longer current. Reopen it before restoring.",true);return;}
 const snapshot=revision.snapshot||{};
 if(!snapshot.kind||typeof snapshot.title!=="string"||typeof snapshot.content!=="string"||!["private","shared","public"].includes(snapshot.visibility)){
  notify("This revision does not contain a complete restorable snapshot.",true);return;
 }
 if(noteRevisionRestoreInFlight)return;
 noteRevisionRestoreInFlight=true;
 try{
  if(!window.confirm("Restore revision "+revision.revision+"? This creates a new revision; existing history is preserved."))return;
  if(!isCurrent()){notify("Workspace or revision history changed. Reopen it before restoring.",true);return;}
  await api("/v1/knowledge/"+encodeURIComponent(recordId),{method:"PUT",body:JSON.stringify({kind:snapshot.kind,title:snapshot.title,content:snapshot.content,visibility:snapshot.visibility})});
  if(selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch)return;
  if(isCurrent())invalidateNoteHistory();
  notify("Revision restored as a new immutable revision.");
  await loadNotes();
 }catch(error){if(isCurrent())notify(error.message,true);}
 finally{noteRevisionRestoreInFlight=false;}
}
function renderNoteHistory(){
 const recordId=noteHistoryRecordId;
 const requestId=notesHistoryLoadGeneration;
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const query=$("#note-history-filter").value.trim().toLocaleLowerCase();
 const filtered=noteHistoryRevisions.filter(revision=>{
  const snapshot=revision.snapshot||{};
  const searchable=[revision.revision,revision.actor,revision.created_at,revision.change_reason,snapshot.title,snapshot.content]
   .map(value=>String(value??"")).join("\n").toLocaleLowerCase();
  return !query||searchable.includes(query);
 });
 $("#note-history-count").textContent="Showing "+filtered.length+" of "+noteHistoryRevisions.length+" loaded revisions";
 renderList($("#note-history-list"),filtered,noteHistoryRevisions.length?"No revisions match this filter.":"No revision history available.",revision=>{
  const snapshot=revision.snapshot||{};
  const card=itemCard("Revision "+revision.revision+" · "+revision.actor,String(snapshot.title??"")+"\n"+String(snapshot.content??""),revision.created_at+" · "+revision.change_reason);
  card.append(actionButton("Download revision Markdown",()=>downloadNoteRevisionAsMarkdown(revision)));
  card.append(actionButton("Restore this revision",()=>restoreNoteRevision(recordId,revision,requestId,workspaceId,workspaceEpoch)));
  return card;
 });
}
async function openNoteHistory(recordId){
 invalidateNoteHistory();
 noteHistoryRecordId=recordId;
 const requestId=++notesHistoryLoadGeneration;
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const isCurrent=()=>requestId===notesHistoryLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch;
 const panel=$("#note-history-panel");
 const list=$("#note-history-list");
 const count=$("#note-history-count");
 if(list){list.classList.add("empty-state");list.textContent="Loading revision history...";}
 if(count)count.textContent="Loading revisions...";
 panel.classList.remove("hidden");
 $("#note-editor").classList.add("hidden");
 panel.scrollIntoView({behavior:"auto",block:"start"});
 try{
  const revisions=await api("/v1/knowledge/"+encodeURIComponent(recordId)+"/revisions?limit=100");
  if(!isCurrent())return;
  if(!Array.isArray(revisions))throw new Error("The revision history response was invalid.");
  noteHistoryRevisions=revisions;
  $("#note-history-filter").value="";
  renderNoteHistory();
 }catch(error){
  if(isCurrent()){
   notify(error.message,true);
   if(list){list.replaceChildren();list.classList.add("empty-state");list.textContent="Could not load revision history.";}
   if(count)count.textContent="";
  }
 }
}
function describeSourceLocator(locator){
 if(locator.kind==="pdf_page_ocr")return "PDF page "+locator.page+" · OCR · mean word confidence "+Number(locator.ocr_confidence).toFixed(1)+"%";
 if(locator.kind==="pdf_page")return "PDF page "+locator.page;
 if(locator.kind==="docx_paragraph")return "DOCX paragraph "+(locator.paragraph+1);
 if(locator.kind==="docx_table_row")return "DOCX table "+(locator.table+1)+", row "+(locator.row+1);
 return "Source locator";
}
async function openDocumentSource(documentId,selectedChunkId=null){
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const requestId=++documentSourceLoadGeneration;
 const isCurrent=()=>requestId===documentSourceLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch;
 clearDocumentSourceViewer();
 try{
  const doc=await api("/v1/documents/"+encodeURIComponent(documentId));
  if(!isCurrent())return;
  const viewer=$("#document-source-view");
  $("#source-view-title").textContent=doc.filename;
  const source=doc.source||{};
  $("#source-view-meta").textContent=doc.media_type+" · "+doc.character_count+" characters · SHA-256 "+doc.content_hash+(source.parser?" · parser "+source.parser+" "+source.parser_version:"")+(source.page_count?" · "+source.page_count+" pages":"");
  const originalButton=$("#open-original-source");
  originalButton.classList.toggle("hidden",!source.parser);
  originalButton.onclick=()=>window.open("/v1/documents/"+encodeURIComponent(documentId)+"/source","_blank","noopener");
  const downloadButton=$("#download-original-source");
  downloadButton.classList.toggle("hidden",!source.parser);
  downloadButton.onclick=()=>downloadOriginalDocumentSource(documentId,doc.filename);
  const extractedButton=$("#download-extracted-text");
  extractedButton.classList.toggle("hidden",!(doc.chunks||[]).length);
  extractedButton.disabled=!(doc.chunks||[]).length;
  extractedButton.onclick=()=>downloadExtractedDocumentText(doc);
  const copyReferenceButton=$("#copy-document-reference");
  copyReferenceButton.onclick=()=>copyDocumentReference(doc);
  const locators=source.source_locators||[];
  renderList($("#document-source-chunks"),doc.chunks||[],"This document has no indexed source chunks.",chunk=>{
   const card=element("article","item source-chunk"+(chunk.id===selectedChunkId?" source-chunk-selected":""));
   card.id="source-chunk-"+chunk.id;
   card.append(element("h4","item-title","Passage "+(chunk.ordinal+1)+" · characters "+chunk.start_offset+"–"+chunk.end_offset));
   const matches=locators.filter(locator=>locator.start_offset<chunk.end_offset&&locator.end_offset>chunk.start_offset);
   if(matches.length)card.append(element("div","item-meta",matches.map(describeSourceLocator).join(" · ")));
   const passage=element("pre","source-passage",chunk.content);
   passage.tabIndex=0;
   card.append(passage);
   card.append(actionButton("Copy passage & source",()=>copySourcePassage(chunk,doc,matches)));
   return card;
  });
  if(!isCurrent()){clearDocumentSourceViewer();return;}
  viewer.classList.remove("hidden");
  viewer.scrollIntoView({behavior:window.matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth",block:"start"});
  if(selectedChunkId){
   const selected=document.getElementById("source-chunk-"+selectedChunkId);
   if(selected){selected.scrollIntoView({behavior:"auto",block:"center"});selected.querySelector("pre")?.focus({preventScroll:true});}
  }
 }catch(error){if(isCurrent())notify(error.message,true);}
}
async function copySourcePassage(chunk,doc,locators){
 const sourceDetails="Source: "+doc.filename+" · document "+doc.id+" · SHA-256 "+doc.content_hash+" · characters "+chunk.start_offset+"–"+chunk.end_offset;
 const locatorDetails=locators.length?" · "+locators.map(describeSourceLocator).join(" · "):"";
 try{
  if(!navigator.clipboard||typeof navigator.clipboard.writeText!=="function")throw new Error("Clipboard access is unavailable in this browser context.");
  await navigator.clipboard.writeText(chunk.content+"\n\n"+sourceDetails+locatorDetails);
  notify("Source passage and citation copied.");
 }catch(error){notify(error.message||"Could not copy source passage.",true);}
}
function groundedAnswerMarkdown(result,query){
 const singleLine=value=>String(value??"Not recorded").replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g," ").trim()||"Not recorded";
 const markdownCell=value=>singleLine(value).replace(/\\/g,"\\\\").replace(/\|/g,"\\|").replace(/\[/g,"\\[").replace(/\]/g,"\\]");
 const citations=Array.isArray(result.citations)?result.citations:[];
 const lines=[
  "# HUMANITY OS grounded answer",
  "",
  "Query: "+singleLine(query),
  "Provider: "+singleLine(result.provider),
  "Model: "+singleLine(result.model),
  "",
  result.answer.trim(),
  "",
  "## Sources",
  ...(citations.length?citations.map(source=>"- ["+markdownCell(source.citation_id)+"] "+markdownCell(source.filename)+" | document "+markdownCell(source.document_id)+" | chunk "+markdownCell(source.chunk_id)+" | characters "+markdownCell(source.start_offset)+"-"+markdownCell(source.end_offset)):["No source citations were returned."])
 ];
 return lines.join("\n");
}
async function copyGroundedAnswer(result,query){
 if(typeof result?.answer!=="string"||!result.answer.trim()){notify("No grounded answer is available to copy.",true);return;}
 try{
  if(!navigator.clipboard||typeof navigator.clipboard.writeText!=="function")throw new Error("Clipboard access is unavailable in this browser context.");
  await navigator.clipboard.writeText(groundedAnswerMarkdown(result,query));
  notify("Grounded answer and source references copied.");
 }catch(error){notify(error.message||"Could not copy grounded answer.",true);}
}
async function copyGroundedCitation(source){
 const singleLine=value=>String(value??"").replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g," ").trim()||"Not recorded";
 if(!source||!source.citation_id){notify("No source citation is available to copy.",true);return;}
 const citation="["+singleLine(source.citation_id)+"] "+singleLine(source.filename)+
  " (document "+singleLine(source.document_id)+", chunk "+singleLine(source.chunk_id)+
  ", characters "+singleLine(source.start_offset)+"-"+singleLine(source.end_offset)+
  (source.truncated?", excerpt truncated":"")+")";
 try{
  if(!navigator.clipboard||typeof navigator.clipboard.writeText!=="function")throw new Error("Clipboard access is unavailable in this browser context.");
  await navigator.clipboard.writeText(citation);
  notify("Source citation copied.");
 }catch(error){notify(error.message||"Could not copy source citation.",true);}
}
function downloadGroundedAnswer(result,query){
 if(typeof result?.answer!=="string"||!result.answer.trim()){notify("No grounded answer is available to download.",true);return;}
 try{
  const markdown=groundedAnswerMarkdown(result,query);
  const slug=String(query||"grounded-answer").normalize("NFKD").replace(/[\u0300-\u036f]/g,"").replace(/[^A-Za-z0-9._-]+/g,"-").replace(/^-+|-+$/g,"").slice(0,60)||"grounded-answer";
  const blob=new Blob([markdown],{type:"text/markdown;charset=utf-8"});
  const url=URL.createObjectURL(blob);
  const link=document.createElement("a");
  link.href=url;
  link.download="humanity-os-grounded-answer-"+slug+".md";
  link.hidden=true;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  notify("Grounded answer Markdown downloaded.");
 }catch(error){notify(error.message||"Could not download grounded answer.",true);}
}
async function copyDocumentReference(doc){
 const singleLine=value=>String(value??"").replace(/[\r\n]+/g," ").trim()||"Not recorded";
 const source=doc.source||{};
 const reference=[
  "HUMANITY OS document reference",
  "Filename: "+singleLine(doc.filename),
  "Document ID: "+singleLine(doc.id),
  "Media type: "+singleLine(doc.media_type),
  "Extracted characters: "+singleLine(doc.character_count),
  "Chunks: "+singleLine(doc.chunk_count),
  "SHA-256: "+singleLine(doc.content_hash),
  ...(source.parser?["Parser: "+singleLine(source.parser),"Parser version: "+singleLine(source.parser_version)]:[]),
  ...(source.page_count?["Pages: "+singleLine(source.page_count)]:[])
 ].join("\n");
 try{
  if(!navigator.clipboard||typeof navigator.clipboard.writeText!=="function")throw new Error("Clipboard access is unavailable in this browser context.");
  await navigator.clipboard.writeText(reference);
  notify("Document reference copied.");
 }catch(error){notify(error.message||"Could not copy document reference.",true);}
}
async function downloadOriginalDocumentSource(documentId,filename){
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const sessionGeneration=authSessionGeneration;
 const button=$("#download-original-source");
 button.disabled=true;
 try{
  const headers=new Headers();
  if(workspaceId)headers.set("X-Humanity-Workspace",workspaceId);
  const response=await fetch("/v1/documents/"+encodeURIComponent(documentId)+"/source",{headers,credentials:"same-origin",cache:"no-store"});
  if(!response.ok){
   const raw=await response.text();let data=null;
   try{data=raw?JSON.parse(raw):null;}catch{data=raw;}
   const detail=data&&typeof data==="object"?data.detail:null;
   throw new Error(detail||"Request failed ("+response.status+")");
  }
  const blob=await response.blob();
  if(selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch||authSessionGeneration!==sessionGeneration)return;
  const url=URL.createObjectURL(blob);
  const candidate=String(filename||"original-document").split(/[\\/]/).pop().replace(/[\u0000-\u001f\u007f]/g,"_").trim();
  const safeFilename=candidate&&candidate!=="."&&candidate!==".."?candidate:"original-document";
  const link=document.createElement("a");
  link.href=url;
  link.download=safeFilename;
  link.hidden=true;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  notify("Original source downloaded.");
 }catch(error){
  if(selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&authSessionGeneration===sessionGeneration)notify(error.message||"Could not download original source.",true);
 }finally{
  if(selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&authSessionGeneration===sessionGeneration)button.disabled=false;
 }
}
async function downloadExtractedDocumentText(doc){
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const sessionGeneration=authSessionGeneration;
 const button=$("#download-extracted-text");
 if(!button||button.disabled)return;
 button.disabled=true;
 try{
  const chunks=Array.isArray(doc.chunks)?[...doc.chunks].sort((a,b)=>Number(a.ordinal)-Number(b.ordinal)):[];
  const expectedLength=Number(doc.character_count);
  const expectedChunks=Number(doc.chunk_count);
  const expectedHash=String(doc.content_hash||"");
  if(!chunks.length||!Number.isSafeInteger(expectedLength)||expectedLength<1||expectedLength>1000000||!Number.isSafeInteger(expectedChunks)||expectedChunks!==chunks.length||!/^[0-9a-f]{64}$/i.test(expectedHash))throw new Error("The complete extracted text is unavailable.");
  const reconstructed=[];
  let cursor=0;
  for(let index=0;index<chunks.length;index+=1){
   const chunk=chunks[index];
   const start=Number(chunk.start_offset),end=Number(chunk.end_offset),content=chunk.content;
   const codePoints=typeof content==="string"?Array.from(content):[];
   if(Number(chunk.ordinal)!==index||!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||typeof content!=="string"||start<0||end<=start||end-start!==codePoints.length||end>expectedLength||start>cursor||(index===0&&start!==0)||end<=cursor)throw new Error("Document chunks are incomplete or inconsistent; download was stopped.");
   const overlap=cursor-start;
   if(overlap>0){
    for(let offset=0;offset<overlap;offset+=1){
     if(codePoints[offset]!==reconstructed[start+offset])throw new Error("Overlapping document chunks disagree; download was stopped.");
    }
   }
   for(let offset=overlap;offset<codePoints.length;offset+=1)reconstructed.push(codePoints[offset]);
   cursor=end;
  }
  if(cursor!==expectedLength||reconstructed.length!==expectedLength)throw new Error("Document chunks do not reconstruct the complete extracted text.");
  const textContent=reconstructed.join("");
  if(!globalThis.crypto?.subtle)throw new Error("This browser cannot verify the document integrity required for download.");
  const digest=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(textContent));
  const hash=[...new Uint8Array(digest)].map(byte=>byte.toString(16).padStart(2,"0")).join("");
  if(hash!==expectedHash.toLowerCase())throw new Error("Extracted text integrity check failed; no file was downloaded.");
  if(selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch||authSessionGeneration!==sessionGeneration)return;
  const candidate=String(doc.filename||"document").split(/[\\/]/).pop().replace(/[\u0000-\u001f\u007f]/g,"_").trim();
  const base=candidate&&candidate!=="."&&candidate!==".."?candidate:"document";
  const stem=base.replace(/\.[^.]*$/,"").trim();
  const safeFilename=(stem&&stem!=="."&&stem!==".."?stem:"document")+".extracted.txt";
  const url=URL.createObjectURL(new Blob([textContent],{type:"text/plain;charset=utf-8"}));
  const link=document.createElement("a");
  link.href=url;link.download=safeFilename;link.hidden=true;
  document.body.append(link);link.click();link.remove();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  notify("Verified extracted text downloaded.");
 }catch(error){
  if(selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&authSessionGeneration===sessionGeneration)notify(error.message||"Could not download extracted text.",true);
 }finally{
  if(selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&authSessionGeneration===sessionGeneration)button.disabled=false;
 }
}
function sourceAction(documentId,chunkId){
 return actionButton("Open source passage",()=>openDocumentSource(documentId,chunkId));
}
let documentLibraryItems=[];let documentPageCursorStack=[null];let documentNextCursor=null;
function getFilteredDocumentLibraryItems(){const query=$("#document-library-query").value.trim().toLocaleLowerCase();const type=$("#document-library-type").value;const sort=$("#document-library-sort").value;const filtered=documentLibraryItems.filter(doc=>{const filename=String(doc.filename||"").toLocaleLowerCase();const matchesName=!query||filename.includes(query);const lower=filename;const matchesType=type==="all"||(type==="pdf"&&lower.endsWith(".pdf"))||(type==="docx"&&lower.endsWith(".docx"))||(type==="text"&&(/\.(txt|md|markdown)$/i.test(lower)));return matchesName&&matchesType;});const byName=(a,b)=>String(a.filename||"").localeCompare(String(b.filename||""),undefined,{numeric:true,sensitivity:"base"});if(sort==="name-asc")filtered.sort(byName);else if(sort==="name-desc")filtered.sort((a,b)=>byName(b,a));else if(sort==="text-desc")filtered.sort((a,b)=>(Number(b.character_count)||0)-(Number(a.character_count)||0)||byName(a,b));return filtered;}
function csvDocumentCell(value){let text=String(value??"");if(/^[\s]*[=+\-@\t\r]/.test(text))text="'"+text;return '"'+text.replace(/"/g,'""')+'"';}
function exportDocumentLibraryCsv(){const items=getFilteredDocumentLibraryItems();if(!items.length){notify("There are no loaded documents matching the current filters.",true);return;}const columns=["id","filename","media_type","character_count","chunk_count","content_hash"];const rows=[columns,...items.map(doc=>columns.map(key=>doc[key]))];const csv="\uFEFF"+rows.map(row=>row.map(csvDocumentCell).join(",")).join("\r\n")+"\r\n";const blob=new Blob([csv],{type:"text/csv;charset=utf-8"});const url=URL.createObjectURL(blob);const link=document.createElement("a");link.href=url;link.download="humanity-os-documents-"+new Date().toISOString().slice(0,10)+".csv";document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);notify("Downloaded "+items.length+" document records from the loaded page as CSV.");}
function renderDocumentLibrary(){const filtered=getFilteredDocumentLibraryItems();$("#document-library-count").textContent=filtered.length+" of "+documentLibraryItems.length+" loaded documents match on this page · Page "+documentPageCursorStack.length+".";$("#document-library-prev").disabled=documentPageCursorStack.length<=1;$("#document-library-next").disabled=!documentNextCursor;$("#document-library-page").textContent="Page "+documentPageCursorStack.length;$("#export-document-library").disabled=filtered.length===0;renderList($("#documents-list"),filtered,documentLibraryItems.length?"No documents match these filters on this page.":"No documents yet.",doc=>{const card=itemCard(doc.filename,doc.character_count+" characters · "+doc.chunk_count+" chunks",doc.media_type+" · SHA-256 "+doc.content_hash);const actions=element("div","item-actions");actions.append(actionButton("Open source",()=>openDocumentSource(doc.id)));actions.append(actionButton("Delete document",async()=>{if(!window.confirm("Delete this document and its original file? Linked memory will remain, but its source citations will be detached and recorded in memory history."))return;try{await api("/v1/documents/"+encodeURIComponent(doc.id)+"?detach_memory_sources=true",{method:"DELETE"});notify("Document and original source deleted. Linked memory provenance detached.");$("#document-source-view").classList.add("hidden");await loadDocuments(true);}catch(error){notify(error.message,true);}},true));card.append(actions);return card;});}
async function loadDocuments(resetToFirstPage=false){if(resetToFirstPage){documentPageCursorStack=[null];documentNextCursor=null;}const workspaceId=selectedWorkspaceId;const workspaceEpoch=workspaceSelectionEpoch;const requestId=++overviewDocumentsLoadGeneration;$("#document-library-prev").disabled=true;$("#document-library-next").disabled=true;const params=new URLSearchParams({limit:"30"});const cursor=documentPageCursorStack[documentPageCursorStack.length-1];if(cursor)params.set("cursor",cursor);let result;try{result=await api("/v1/documents?"+params.toString());}catch(error){if(requestId===overviewDocumentsLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch){renderDocumentLibrary();throw error;}return;}if(requestId!==overviewDocumentsLoadGeneration||selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch)return;const items=result.items||[];documentNextCursor=result.next_cursor||null;if(documentPageCursorStack.length===1){$("#document-count").textContent=String(items.length);renderList($("#overview-documents"),items.slice(0,4),"No documents yet.",doc=>{const card=itemCard(doc.filename,doc.character_count+" characters · "+doc.chunk_count+" chunks",doc.media_type);card.append(actionButton("Open source",()=>{setActiveWorkspaceTab("documents");openDocumentSource(doc.id);}));return card;});}documentLibraryItems=items;renderDocumentLibrary();}
async function loadModelCapabilities(){
 const capabilities=await api("/v1/models/capabilities");
 const configured=capabilities.provider_configured;
 $("#answer-submit").disabled=!configured;
 $("#provider-status").textContent=configured
  ?"Configured provider: "+capabilities.provider_id+" / "+capabilities.model_id+". Source passages are sent only after your per-request approval."
  :"No model provider is configured. Local source context remains available; answer generation is disabled.";
}
function defaultToolArguments(toolName){
 if(toolName==="memory.propose")return JSON.stringify({title:"Memory title",content:"Content to propose",rationale:"Why this should be remembered"},null,2);
 if(toolName==="documents.context")return JSON.stringify({query:"source search",passage_limit:5,max_context_chars:4000},null,2);
 return JSON.stringify({query:"source search",limit:10},null,2);
}
async function loadAgentTools(){
 const agentId=$("#agent-profile").value;
 const result=await api("/v1/agents/tools?agent_id="+encodeURIComponent(agentId));
 const select=$("#agent-tool");
 select.replaceChildren();
 for(const tool of result.items||[]){
  const option=element("option","",tool.name+" · "+tool.risk);
  option.value=tool.name;
  select.append(option);
 }
 const selected=(result.items||[])[0];
 $("#agent-tool-description").textContent=selected?selected.description+" · side effects: "+selected.side_effects+" · separate approval: "+selected.requires_separate_approval:"No tools are available for this profile.";
 if(selected)$("#agent-arguments").value=defaultToolArguments(selected.name);
}
async function loadAgents(){
 const result=await api("/v1/agents");
 const select=$("#agent-profile");
 select.replaceChildren();
 for(const profile of result.items||[]){
  const option=element("option","",profile.name+" · "+profile.id);
  option.value=profile.id;
  select.append(option);
 }
 await loadAgentTools();
 await loadAgentRuns();
}
function getFilteredAgentRuns(){
 const status=$("#agent-run-status-filter").value;
 const profile=$("#agent-run-profile-filter").value;
 const query=$("#agent-run-query").value.trim().toLocaleLowerCase();
 const from=$("#agent-run-date-from").value;
 const to=$("#agent-run-date-to").value;
 const filtered=agentRunItems.filter(run=>{
  if(status!=="all"&&run.status!==status)return false;
  if(profile!=="all"&&run.agent_id!==profile)return false;
  const dateMatch=typeof run.started_at==="string"?/^(\d{4})-(\d{2})-(\d{2})(?:T|$)/.exec(run.started_at):null;
  const runDate=dateMatch?dateMatch[1]+"-"+dateMatch[2]+"-"+dateMatch[3]:"";
  const parsedRunDate=runDate?Date.parse(runDate+"T00:00:00.000Z"):NaN;
  const validRunDate=Number.isFinite(parsedRunDate)&&new Date(parsedRunDate).toISOString().slice(0,10)===runDate;
  if((from||to)&&(!validRunDate||(from&&runDate<from)||(to&&runDate>to)))return false;
  if(query&&!([run.agent_id,run.tool_name,run.status,run.started_at,run.id,run.error_code||""].join(" ").toLocaleLowerCase().includes(query)))return false;
  return true;
 });
 const sort=$("#agent-run-sort").value;
 const byText=(left,right)=>String(left??"").localeCompare(String(right??""),undefined,{numeric:true,sensitivity:"base"});
 const byNewest=(left,right)=>{
  const leftTime=Date.parse(left.started_at)||0;
  const rightTime=Date.parse(right.started_at)||0;
  return rightTime-leftTime||byText(right.id,left.id);
 };
 if(sort==="oldest")filtered.sort((left,right)=>byNewest(right,left));
 else if(sort==="profile")filtered.sort((left,right)=>byText(left.agent_id,right.agent_id)||byNewest(left,right));
 else if(sort==="status")filtered.sort((left,right)=>byText(left.status,right.status)||byNewest(left,right));
 else filtered.sort(byNewest);
 return filtered;
}
function csvAgentRunCell(value){
 let text=String(value??"");
 if(/^[\s]*[=+\-@\t\r]/.test(text))text="'"+text;
 return '"'+text.replace(/"/g,'""')+'"';
}
function exportAgentRunsCsv(){
 const items=getFilteredAgentRuns();
 if(!items.length){notify("There are no loaded agent runs matching the current filters.",true);return;}
 const columns=["id","agent_id","tool_name","status","started_at","error_code"];
 const rows=[columns,...items.map(run=>columns.map(key=>run[key]))];
 const csv="\uFEFF"+rows.map(row=>row.map(csvAgentRunCell).join(",")).join("\r\n")+"\r\n";
 const blob=new Blob([csv],{type:"text/csv;charset=utf-8"});
 const url=URL.createObjectURL(blob);
 const link=document.createElement("a");
 link.href=url;
 link.download="humanity-os-agent-runs-"+new Date().toISOString().slice(0,10)+".csv";
 link.hidden=true;
 document.body.append(link);
 link.click();
 link.remove();
 window.setTimeout(()=>URL.revokeObjectURL(url),1000);
 notify("Downloaded "+items.length+" loaded agent run records as CSV.");
}
function exportAgentRunsJson(){
 const items=getFilteredAgentRuns();
 if(!items.length){notify("There are no loaded agent runs matching the current filters.",true);return;}
 const columns=["id","agent_id","tool_name","status","started_at","error_code"];
 const records=items.map(run=>Object.fromEntries(columns.map(key=>[key,run[key]??null])));
 const json=JSON.stringify(records,null,2)+"\n";
 const blob=new Blob([json],{type:"application/json;charset=utf-8"});
 const url=URL.createObjectURL(blob);
 const link=document.createElement("a");
 link.href=url;
 link.download="humanity-os-agent-runs-"+new Date().toISOString().slice(0,10)+".json";
 link.hidden=true;
 document.body.append(link);
 link.click();
 link.remove();
 window.setTimeout(()=>URL.revokeObjectURL(url),1000);
 notify("Downloaded "+items.length+" loaded agent run records as JSON.");
}
function renderAgentRuns(){
 const filtered=getFilteredAgentRuns();
 const status=$("#agent-run-status-filter").value;
 const profile=$("#agent-run-profile-filter").value;
 const query=$("#agent-run-query").value.trim().toLocaleLowerCase();
 const from=$("#agent-run-date-from").value;
 const to=$("#agent-run-date-to").value;
 const hasFilters=status!=="all"||profile!=="all"||query!==""||from!==""||to!==""||$("#agent-run-sort").value!=="recent";
 $("#agent-run-clear-filters").disabled=!hasFilters;
 $("#export-agent-runs").disabled=filtered.length===0;
 $("#export-agent-runs-json").disabled=filtered.length===0;
 $("#agent-run-count").textContent="Showing "+filtered.length+" of "+agentRunItems.length+" loaded runs (latest "+$("#agent-run-limit").value+").";
 const emptyMessage=from&&to&&from>to?"From date must be on or before Through date.":agentRunItems.length===0?"No agent runs yet.":"No agent runs match these filters.";
 renderList($("#agent-runs"),filtered,emptyMessage,run=>
  itemCard(run.agent_id+" · "+run.tool_name,run.status,run.started_at+" · run "+run.id+" · "+(run.error_code||"no error")));
}
async function loadAgentRuns(){
 const workspaceId=selectedWorkspaceId;const workspaceEpoch=workspaceSelectionEpoch;const requestId=++overviewAgentRunsLoadGeneration;
 const limit=$("#agent-run-limit").value;const loadStatus=$("#agent-run-load-status");loadStatus.textContent="Loading recent agent runs…";let result;try{result=await api("/v1/agents/runs?limit="+encodeURIComponent(limit));}catch(error){if(requestId===overviewAgentRunsLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch){loadStatus.textContent="Could not load agent run history. Previously loaded records are unchanged. Use Refresh to try again.";$("#agent-run-limit").value=String(agentRunLoadedLimit);renderAgentRuns();throw error;}return;}
 if(requestId!==overviewAgentRunsLoadGeneration||selectedWorkspaceId!==workspaceId||workspaceSelectionEpoch!==workspaceEpoch)return;
 agentRunItems=result.items||[];
 agentRunLoadedLimit=Number(limit);
 loadStatus.textContent="Loaded "+agentRunItems.length+" recent agent run(s).";
 const profile=$("#agent-run-profile-filter");const previousProfile=profile.value;
 profile.replaceChildren(element("option","","All profiles"));profile.lastElementChild.value="all";
 for(const id of [...new Set(agentRunItems.map(run=>run.agent_id))].sort()){
  const option=element("option","",id);option.value=id;profile.append(option);
 }
 profile.value=agentRunItems.some(run=>run.agent_id===previousProfile)?previousProfile:"all";
 const status=$("#agent-run-status-filter");const previousStatus=status.value;
 status.replaceChildren(element("option","","All statuses"));status.lastElementChild.value="all";
 for(const value of [...new Set(agentRunItems.map(run=>run.status))].filter(Boolean).sort()){
  const option=element("option","",value);option.value=value;status.append(option);
 }
 status.value=agentRunItems.some(run=>run.status===previousStatus)?previousStatus:"all";
 renderAgentRuns();
 renderList($("#overview-agent-runs"),agentRunItems.slice(0,4),"No agent runs yet.",run=>
  itemCard(run.agent_id+" · "+run.tool_name,run.status,run.started_at+" · run "+run.id));
}
let proposalCursorStack=[null];let proposalNextCursor=null;let memoryCursorStack=[null];let memoryNextCursor=null;
async function loadMemory(){
 const proposalStatus=$("#proposal-status-filter").value;const memoryStatus=$("#memory-status-filter").value;
 const proposalParams=new URLSearchParams({status:proposalStatus,limit:"30"});const proposalCursor=proposalCursorStack[proposalCursorStack.length-1];if(proposalCursor)proposalParams.set("cursor",proposalCursor);
 const memoryParams=new URLSearchParams({status:memoryStatus,limit:"30"});const memoryCursor=memoryCursorStack[memoryCursorStack.length-1];if(memoryCursor)memoryParams.set("cursor",memoryCursor);
 const values=await Promise.all([api("/v1/memory/proposals?"+proposalParams.toString()),api("/v1/memories?"+memoryParams.toString()),api("/v1/memory/events")]);
 const proposals=values[0].items||[];const memories=values[1].items||[];const events=values[2].items||[];proposalNextCursor=values[0].next_cursor||null;memoryNextCursor=values[1].next_cursor||null;
 $("#proposal-page").textContent="Page "+proposalCursorStack.length;$("#proposal-prev").disabled=proposalCursorStack.length===1;$("#proposal-next").disabled=!proposalNextCursor;
 $("#memory-page").textContent="Page "+memoryCursorStack.length;$("#memory-prev").disabled=memoryCursorStack.length===1;$("#memory-next").disabled=!memoryNextCursor;
 $("#proposal-count").textContent=String(values[0].pending_count??"—");
 renderList($("#overview-memory"),proposalStatus==="pending_review"?proposals.slice(0,3):[],"No pending proposals.",p=>itemCard(p.title,p.content.slice(0,140),"Pending review · "+p.id));
 renderList($("#proposals-list"),proposals,"No pending proposals.",proposal=>{
  const card=itemCard(proposal.title,proposal.content,proposal.rationale);
  if(proposal.source_document_id)card.append(element("div","item-meta","Source: "+proposal.source_document_id+" · chunk "+proposal.source_chunk_id));
  const actions=element("div","item-actions");
  if(proposal.source_document_id&&proposal.source_chunk_id)actions.append(sourceAction(proposal.source_document_id,proposal.source_chunk_id));
  if(proposal.status==="pending_review"){
   actions.append(actionButton("Approve memory",async()=>{try{await api("/v1/memory/proposals/"+encodeURIComponent(proposal.id)+"/approve",{method:"POST"});notify("Memory approved.");await loadMemory();}catch(error){notify(error.message,true);}}));
   actions.append(actionButton("Reject",async()=>{try{await api("/v1/memory/proposals/"+encodeURIComponent(proposal.id)+"/reject",{method:"POST"});notify("Proposal rejected.");await loadMemory();}catch(error){notify(error.message,true);}},true));
  }
  card.append(actions);return card;
 });
 renderList($("#memories-list"),memories,"No approved memories yet.",memory=>{
  const card=itemCard(memory.title,memory.content,memory.status+" · "+memory.content_hash);const actions=element("div","item-actions");const archived=memory.status==="archived";
  actions.append(actionButton(archived?"Restore":"Archive",async()=>{try{await api("/v1/memories/"+encodeURIComponent(memory.id)+"/"+(archived?"restore":"archive"),{method:"POST"});notify(archived?"Memory restored.":"Memory archived.");await loadMemory();}catch(error){notify(error.message,true);}}));
  card.append(actions);return card;
 });
 renderList($("#memory-events"),events,"No memory events yet.",event=>itemCard(event.event_type.replaceAll("_"," "),event.details,event.actor+" · "+event.occurred_at));
}
async function loadSecurity(){
 const [sessionsResult,eventsResult]=await Promise.all([api("/auth/sessions"),api("/auth/events?limit=30")]);
 const sessions=sessionsResult.items||[];
 renderList($("#sessions-list"),sessions,"No active browser sessions.",session=>
  itemCard(session.is_current?"This browser session":"Other browser session",session.is_current?"Currently signed in":"Can be revoked from this browser", "Created "+session.created_at+" · expires "+session.expires_at));
 $("#revoke-other-sessions").disabled=!sessions.some(session=>!session.is_current);
 renderList($("#security-events"),eventsResult.items||[],"No security events recorded.",event=>
  itemCard(event.event_type.replaceAll("_"," "),event.occurred_at,event.subject&&event.subject.startsWith("count:")?event.subject:"Local owner event"));
}

async function loadInvitations(){
 const result=await api("/auth/invitations");
 renderList($("#invitations-list"),result.items||[],"No invitations have been created.",invite=>{
  const state=invite.consumed_at?"Used or revoked":(new Date(invite.expires_at)<=new Date()?"Expired":"Pending");
  const card=itemCard(invite.role+" invitation",state,"Created "+invite.created_at+" · expires "+invite.expires_at);
  if(!invite.consumed_at&&new Date(invite.expires_at)>new Date()){
   const actions=element("div","item-actions");
   actions.append(actionButton("Revoke",async()=>{
    if(!window.confirm("Revoke this invitation? The token will stop working."))return;
    try{await api("/auth/invitations/"+encodeURIComponent(invite.id),{method:"DELETE"});notify("Invitation revoked.");await loadInvitations();}catch(error){notify(error.message,true);}
   },true));
   card.append(actions);
  }
  return card;
 });
}
async function loadMembers(){
 const result=await api("/auth/members");
 const members=result.items||[];
 const activeOwnerCount=members.filter(member=>
  member.role==="owner"&&member.membership_status==="active"&&member.principal_status==="active"
 ).length;
 const grantsByMember=new Map();
 await Promise.all(members.filter(member=>member.role==="reviewer"&&member.membership_status==="active").map(async member=>{
  try{const grants=await api("/auth/members/"+encodeURIComponent(member.principal_id)+"/capabilities");grantsByMember.set(member.principal_id,grants.items||[]);}
  catch(error){grantsByMember.set(member.principal_id,[]);notify(error.message,true);}
 }));
 renderList($("#members-list"),members,"No workspace members found.",member=>{
  const card=itemCard(member.display_name,member.principal_id,"Joined "+member.created_at+" · account "+member.principal_status);
  const controls=element("div","member-controls");
  const isLastActiveOwner=activeOwnerCount===1&&member.role==="owner"&&member.membership_status==="active"&&member.principal_status==="active";
  const role=element("select","member-role");role.setAttribute("aria-label","Role for "+member.display_name);
  for(const value of ["owner","admin","editor","reviewer","viewer"]){const option=element("option","",value[0].toUpperCase()+value.slice(1));option.value=value;if(value==="owner"&&member.role!=="owner")option.disabled=true;if(isLastActiveOwner&&value!=="owner")option.disabled=true;role.append(option);}
  role.value=member.role;
  const status=element("select","member-status");status.setAttribute("aria-label","Membership status for "+member.display_name);
  for(const value of ["active","suspended","revoked"]){const option=element("option","",value[0].toUpperCase()+value.slice(1));option.value=value;if(isLastActiveOwner&&value!=="active")option.disabled=true;status.append(option);}
  status.value=member.membership_status;
  const save=actionButton("Save access",async()=>{
   if(isLastActiveOwner&&(role.value!=="owner"||status.value!=="active")){notify("This is the workspace's only active Owner. Add another active Owner before changing this access.",true);return;}
   try{await api("/auth/members/"+encodeURIComponent(member.principal_id),{method:"PATCH",body:JSON.stringify({role:role.value,status:status.value})});notify("Membership updated.");await loadMembers();}catch(error){notify(error.message,true);}
  });
  controls.append(role,status,save);card.append(controls);
  if(isLastActiveOwner){
   const guardHint=element("p","hint","This is the workspace's only active Owner. Add another active Owner before changing this role or membership status.");
   guardHint.id="last-active-owner-guard";
   role.setAttribute("aria-describedby",guardHint.id);
   status.setAttribute("aria-describedby",guardHint.id);
   card.append(guardHint);
  }
  if(member.role==="reviewer"&&member.membership_status==="active"){
   const grantPanel=element("div","reviewer-capabilities");
   grantPanel.append(element("div","item-meta","Optional review permissions"));
   const activeGrants=new Map((grantsByMember.get(member.principal_id)||[]).map(grant=>[grant.capability,grant]));
   for(const [capability,labelText] of [["memory:approve","Approve memory"],["conflicts:resolve","Resolve conflicts"],["claims:assess","Assess claims"],["evidence:review","Review evidence"]]){
     const label=element("label","capability-option");
     const checkbox=element("input");checkbox.type="checkbox";checkbox.checked=activeGrants.has(capability);
     checkbox.addEventListener("change",async()=>{
      checkbox.disabled=true;
      try{
       if(checkbox.checked){
        const created=await api("/auth/members/"+encodeURIComponent(member.principal_id)+"/capabilities",{method:"POST",body:JSON.stringify({capability})});
        activeGrants.set(capability,{id:created.id,capability});
       }else{
        const grant=activeGrants.get(capability);
        if(grant)await api("/auth/members/"+encodeURIComponent(member.principal_id)+"/capabilities/"+encodeURIComponent(grant.id),{method:"DELETE"});
        activeGrants.delete(capability);
       }
       notify("Reviewer permissions updated.");
      }catch(error){checkbox.checked=!checkbox.checked;notify(error.message,true);}
      finally{checkbox.disabled=false;}
     });
     label.append(checkbox,document.createTextNode(labelText));grantPanel.append(label);
   }
   card.append(grantPanel);
  }
  return card;
 });
}
async function loadPeopleAccess(){try{await Promise.all([loadInvitations(),loadMembers()]);}catch(error){if(/Authentication required/i.test(error.message)){csrfToken=null;setSignedIn(false);}notify(error.message,true);}}

async function refreshAll(){try{await Promise.all([loadNotes(),loadDocuments(),loadMemory(),loadModelCapabilities(),loadAgents(),loadSecurity()]);}catch(error){if(/Authentication required/i.test(error.message)){csrfToken=null;setSignedIn(false);}notify(error.message,true);}}
const invitationToken=new URLSearchParams(window.location.search).get("invite");
if(invitationToken){
 $("#login-form").classList.add("hidden");
 $("#invite-accept-panel").classList.remove("hidden");
}
$("#invite-accept-form").addEventListener("submit",async event=>{
 event.preventDefault();
 try{
  await api("/auth/invitations/accept",{method:"POST",body:JSON.stringify({token:invitationToken,handle:$("#invite-handle").value,display_name:$("#invite-display-name").value,password:$("#invite-password").value})});
  $("#invite-accept-form").reset();
  notify("Invitation accepted. Sign in with your new account handle.");
  window.history.replaceState({},"",window.location.pathname);
  $("#invite-accept-panel").classList.add("hidden");
  $("#login-form").classList.remove("hidden");
  $("#password").focus();
 }catch(error){notify(error.message,true);}
});
$("#invitation-form").addEventListener("submit",async event=>{
 event.preventDefault();
 try{
  const result=await api("/auth/invitations",{method:"POST",body:JSON.stringify({role:$("#invitation-role").value,lifetime_days:Number($("#invitation-lifetime").value)})});
  const link=window.location.origin+"/?invite="+encodeURIComponent(result.token);
  $("#invitation-link").value=link;
  $("#invitation-result").classList.remove("hidden");
  notify("Invitation created. Copy and share the one-time link.");
  await loadInvitations();
 }catch(error){notify(error.message,true);}
});
$("#copy-invitation-link").addEventListener("click",async()=>{
 try{await navigator.clipboard.writeText($("#invitation-link").value);notify("Invitation link copied.");}
 catch{ $("#invitation-link").focus();$("#invitation-link").select();notify("Copy is unavailable here. Select and copy the invitation link manually.",true);}
});
$("#refresh-invitations").addEventListener("click",()=>loadInvitations().catch(error=>notify(error.message,true)));
$("#refresh-members").addEventListener("click",()=>loadMembers().catch(error=>notify(error.message,true)));
async function routeAuthenticatedSession(session){
 invalidateAuthSession();
 $("#workspace-select-view").classList.add("hidden");
 if(session.role!=="owner"){
  setSignedIn(false);
  $("#login-view").classList.add("hidden");
  $("#member-access-view").classList.remove("hidden");
  notify("Account active. Collaborative workspace access is not enabled yet.");
  return;
 }
 $("#member-access-view").classList.add("hidden");
 setSignedIn(true);
 await refreshAll();
 const rememberedTab=readRememberedWorkspaceTab();
 setActiveWorkspaceTab(rememberedTab,{persist:false,loadContent:false});
 if(rememberedTab==="members")await loadPeopleAccess();
 notify("Workspace unlocked.");
}
$("#login-form").addEventListener("submit",async event=>{
 event.preventDefault();
 try{
  invalidateAuthSession();
  setSelectedWorkspaceId(null);
  const handle=$("#login-handle").value.trim();
  const result=handle
   ?await api("/auth/login/account",{method:"POST",body:JSON.stringify({handle:handle,password:$("#password").value})})
   :await api("/auth/login",{method:"POST",body:JSON.stringify({password:$("#password").value})});
  csrfToken=result.csrf_token;
  $("#password").value="";$("#login-handle").value="";
  try{
   const session=await api("/auth/session");
   await routeAuthenticatedSession(session);
  }catch(error){
   if(!error.message.includes("Select a workspace"))throw error;
   const workspaces=await api("/auth/workspaces");
   const select=$("#workspace-choice");select.replaceChildren();
   for(const workspace of workspaces.items||[]){
    const option=element("option","",workspace.name+" · "+workspace.role);
    option.value=workspace.workspace_id;select.append(option);
   }
   if(!select.options.length)throw new Error("No active workspace memberships were found.");
   $("#login-view").classList.add("hidden");
   $("#workspace-select-view").classList.remove("hidden");
   notify("Choose the workspace to continue.");
  }
 }catch(error){notify(error.message,true);}
});
$("#workspace-select-form").addEventListener("submit",async event=>{
 event.preventDefault();
 setSelectedWorkspaceId($("#workspace-choice").value);
 try{const session=await api("/auth/session");await routeAuthenticatedSession(session);}
 catch(error){setSelectedWorkspaceId(null);notify(error.message,true);}
});
$("#member-access-signout").addEventListener("click",async()=>{invalidateAuthSession();try{await api("/auth/logout",{method:"POST"});csrfToken=null;setSelectedWorkspaceId(null);clearRememberedWorkspaceTab();$("#member-access-view").classList.add("hidden");$("#workspace-select-view").classList.add("hidden");setSignedIn(false);notify("Signed out.");}catch(error){notify(error.message,true);}});
logoutButton.addEventListener("click",async()=>{invalidateAuthSession();try{await api("/auth/logout",{method:"POST"});csrfToken=null;setSelectedWorkspaceId(null);clearRememberedWorkspaceTab();$("#workspace-select-view").classList.add("hidden");$("#member-access-view").classList.add("hidden");setSignedIn(false);notify("Signed out.");}catch(error){notify(error.message,true);}});
$("#note-form").addEventListener("submit",async event=>{event.preventDefault();try{await api("/v1/knowledge",{method:"POST",body:JSON.stringify({kind:"observation",title:$("#note-title").value,content:$("#note-content").value,visibility:"private"})});$("#note-form").reset();notify("Note saved.");await loadNotes();}catch(error){notify(error.message,true);}});
$("#note-edit-form").addEventListener("submit",async event=>{event.preventDefault();const id=$("#note-edit-id").value;try{await api("/v1/knowledge/"+encodeURIComponent(id),{method:"PUT",body:JSON.stringify({kind:$("#note-edit-kind").value,title:$("#note-edit-title").value,content:$("#note-edit-content").value,visibility:$("#note-edit-visibility").value})});$("#note-editor").classList.add("hidden");notify("Knowledge record updated. A new immutable revision was recorded.");await loadNotes();}catch(error){notify(error.message,true);}});
$("#note-edit-cancel").addEventListener("click",()=>$("#note-editor").classList.add("hidden"));
$("#note-history-close").addEventListener("click",()=>{invalidateNoteHistory();$("#note-history-panel").classList.add("hidden");});
$("#note-history-filter").addEventListener("input",renderNoteHistory);
$("#note-search").addEventListener("input",()=>{$("#clear-note-search").disabled=!$("#note-search").value;window.clearTimeout(statusTimeout);statusTimeout=window.setTimeout(()=>loadNotes().catch(error=>notify(error.message,true)),220);});
$("#note-sort").addEventListener("change",renderNotesPage);
$("#clear-note-search").addEventListener("click",()=>{$("#note-search").value="";notesCursorStack=[null];notesQuery=null;$("#note-search").dispatchEvent(new Event("input",{bubbles:true}));$("#note-search").focus();});
$("#export-notes").addEventListener("click",()=>exportNotesAsMarkdown());
$("#refresh-notes").addEventListener("click",()=>loadNotes().catch(error=>notify(error.message,true)));
$("#notes-prev").addEventListener("click",()=>{if(notesCursorStack.length>1){notesCursorStack.pop();loadNotes().catch(error=>notify(error.message,true));}});
$("#notes-next").addEventListener("click",()=>{if(notesNextCursor){notesCursorStack.push(notesNextCursor);loadNotes().catch(error=>notify(error.message,true));}});
$("#document-form").addEventListener("submit",async event=>{event.preventDefault();try{await api("/v1/documents",{method:"POST",body:JSON.stringify({filename:$("#document-filename").value,content:$("#document-content").value})});$("#document-form").reset();notify("Document added locally.");await loadDocuments(true);}catch(error){notify(error.message,true);}});
function updateDocumentOcrAvailability(){const file=$("#document-binary-file").files[0];const isPdf=Boolean(file&&file.name.toLowerCase().endsWith(".pdf"));$("#document-ocr").disabled=!isPdf;if(!isPdf)$("#document-ocr").checked=false;}
$("#document-binary-file").addEventListener("change",updateDocumentOcrAvailability);
$("#upload-binary-document").addEventListener("click",async()=>{const input=$("#document-binary-file");const file=input.files[0];if(!file){notify("Choose a PDF or DOCX file first.",true);return;}if(file.size>10*1024*1024){notify("Source file exceeds the 10 MiB limit.",true);return;}const lowerName=file.name.toLowerCase();const isPdf=lowerName.endsWith(".pdf");const isDocx=lowerName.endsWith(".docx");if(!isPdf&&!isDocx){notify("Only PDF and DOCX files are supported here.",true);return;}const mediaType=isPdf?"application/pdf":"application/vnd.openxmlformats-officedocument.wordprocessingml.document";const params=new URLSearchParams({filename:file.name});if(isPdf&&$("#document-ocr").checked)params.set("ocr","true");const button=$("#upload-binary-document");button.disabled=true;try{await api("/v1/documents/file?"+params.toString(),{method:"POST",headers:{"Content-Type":mediaType},body:file});input.value="";$("#document-ocr").checked=false;updateDocumentOcrAvailability();notify("Source file uploaded and indexed locally.");try{await loadDocuments(true);}catch(error){notify("Source file uploaded, but the document list could not be refreshed. Use Refresh to try again.",true);}}catch(error){notify(error.message||"Could not upload source file.",true);}finally{button.disabled=false;}});
$("#document-query").addEventListener("input",invalidateDocumentSearches);
$("#document-search-form").addEventListener("submit",async event=>{event.preventDefault();const query=$("#document-query").value.trim();const workspaceId=selectedWorkspaceId;const workspaceEpoch=workspaceSelectionEpoch;const sessionGeneration=authSessionGeneration;const requestId=++documentSearchLoadGeneration;const isCurrent=()=>requestId===documentSearchLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&authSessionGeneration===sessionGeneration&&$("#document-query").value.trim()===query;renderList($("#document-results"),[],"Searching source chunks...",()=>null);try{const result=await api("/v1/documents/search",{method:"POST",body:JSON.stringify({query:query,limit:20})});if(!isCurrent())return;renderList($("#document-results"),result.items||[],"No matching source chunks.",match=>{const card=itemCard(match.filename,match.excerpt,"Document "+match.document_id+" · chunk "+match.chunk_id+" · chars "+match.start_offset+"-"+match.end_offset);const actions=element("div","item-actions");actions.append(sourceAction(match.document_id,match.chunk_id));card.append(actions);return card;});}catch(error){if(isCurrent())notify(error.message,true);}});
$("#memory-proposal-form").addEventListener("submit",async event=>{event.preventDefault();try{await api("/v1/memory/proposals",{method:"POST",body:JSON.stringify({title:$("#memory-title").value,content:$("#memory-content").value,rationale:$("#memory-rationale").value})});$("#memory-proposal-form").reset();notify("Proposal submitted. Approval is still required.");await loadMemory();}catch(error){notify(error.message,true);}});
$("#prepare-context").addEventListener("click",async()=>{const query=$("#document-query").value.trim();if(!query){notify("Enter a search query first.",true);return;}const workspaceId=selectedWorkspaceId;const workspaceEpoch=workspaceSelectionEpoch;const sessionGeneration=authSessionGeneration;const requestId=++documentContextLoadGeneration;const isCurrent=()=>requestId===documentContextLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&authSessionGeneration===sessionGeneration&&$("#document-query").value.trim()===query;renderList($("#context-results"),[],"Preparing local source context...",()=>null);try{const result=await api("/v1/documents/context",{method:"POST",body:JSON.stringify({query:query,passage_limit:5,max_context_chars:8000})});if(!isCurrent())return;const card=itemCard("Prepared source context",result.context,"Local lexical retrieval · model called: "+result.processing.model_called+" · external processing: "+result.processing.external_processing);for(const source of result.passages){const row=element("div","source-reference");row.append(element("div","item-meta","["+source.citation_id+"] "+source.filename+" · document "+source.document_id+" · chunk "+source.chunk_id+" · chars "+source.start_offset+"-"+source.end_offset+(source.truncated?" · excerpt truncated":"")));row.append(sourceAction(source.document_id,source.chunk_id));row.append(actionButton("Copy citation",()=>copyGroundedCitation(source)));card.append(row);}renderList($("#context-results"),[card],"No matching source context.",item=>item);notify("Source context prepared locally.");}catch(error){if(isCurrent())notify(error.message,true);}});
$("#answer-form").addEventListener("submit",async event=>{
 event.preventDefault();
 if(!$("#provider-consent").checked){notify("Explicit provider consent is required.",true);return;}
 const query=$("#document-query").value.trim();
 if(!query){notify("Enter a source search query first.",true);return;}
 const workspaceId=selectedWorkspaceId;
 const workspaceEpoch=workspaceSelectionEpoch;
 const sessionGeneration=authSessionGeneration;
 const requestId=++documentAnswerLoadGeneration;
 const isCurrent=()=>requestId===documentAnswerLoadGeneration&&selectedWorkspaceId===workspaceId&&workspaceSelectionEpoch===workspaceEpoch&&authSessionGeneration===sessionGeneration&&$("#document-query").value.trim()===query;
 renderList($("#answer-results"),[],"Generating grounded answer...",()=>null);
 try{
  const result=await api("/v1/documents/answer",{method:"POST",body:JSON.stringify({query:query,allow_provider_processing:true,passage_limit:5,max_context_chars:8000,max_output_tokens:768})});
  if(!isCurrent())return;
  const card=itemCard("Grounded answer",result.answer,"Provider "+result.provider+" · model "+result.model+" · semantic entailment independently verified: "+result.processing.semantic_entailment_verified);
  for(const source of result.citations){const row=element("div","source-reference");row.append(element("div","item-meta","["+source.citation_id+"] "+source.filename+" · document "+source.document_id+" · chunk "+source.chunk_id+" · chars "+source.start_offset+"-"+source.end_offset));row.append(sourceAction(source.document_id,source.chunk_id));row.append(actionButton("Copy citation",()=>copyGroundedCitation(source)));card.append(row);}
  const answerActions=element("div","item-actions");
  answerActions.append(actionButton("Copy answer with citations",()=>copyGroundedAnswer(result,query)));
  answerActions.append(actionButton("Download answer Markdown",()=>downloadGroundedAnswer(result,query)));
  card.append(answerActions);
  renderList($("#answer-results"),[card],"No grounded answer returned.",item=>item);
  $("#provider-consent").checked=false;
  notify("Answer generated. Review its source citations.");
 }catch(error){if(isCurrent())notify(error.message,true);}
});
$("#close-source-view").addEventListener("click",()=>{$("#document-source-view").classList.add("hidden");$("#refresh-documents").focus();});
$("#document-library-query").addEventListener("input",renderDocumentLibrary);
$("#export-document-library").addEventListener("click",exportDocumentLibraryCsv);
$("#document-library-type").addEventListener("change",renderDocumentLibrary);
$("#document-library-sort").addEventListener("change",renderDocumentLibrary);
$("#document-library-prev").addEventListener("click",()=>{if(documentPageCursorStack.length<=1)return;documentPageCursorStack.pop();loadDocuments().catch(error=>notify(error.message,true));});
$("#document-library-next").addEventListener("click",()=>{if(!documentNextCursor)return;documentPageCursorStack.push(documentNextCursor);loadDocuments().catch(error=>notify(error.message,true));});
$("#refresh-documents").addEventListener("click",()=>loadDocuments(true).catch(error=>notify(error.message,true)));
$("#agent-profile").addEventListener("change",()=>loadAgentTools().catch(error=>notify(error.message,true)));
$("#agent-tool").addEventListener("change",async()=>{
 $("#agent-arguments").value=defaultToolArguments($("#agent-tool").value);
 try{
  const result=await api("/v1/agents/tools?agent_id="+encodeURIComponent($("#agent-profile").value));
  const selected=(result.items||[]).find(tool=>tool.name===$("#agent-tool").value);
  if(selected)$("#agent-tool-description").textContent=selected.description+" · side effects: "+selected.side_effects+" · separate approval: "+selected.requires_separate_approval;
 }catch(error){notify(error.message,true);}
});
$("#agent-form").addEventListener("submit",async event=>{
 event.preventDefault();
 try{
  const argumentsValue=JSON.parse($("#agent-arguments").value);
  if(!argumentsValue||Array.isArray(argumentsValue)||typeof argumentsValue!=="object")throw new Error("Tool arguments must be a JSON object.");
  const result=await api("/v1/agents/"+encodeURIComponent($("#agent-profile").value)+"/invoke",{method:"POST",body:JSON.stringify({tool_name:$("#agent-tool").value,arguments:argumentsValue})});
  $("#agent-result").textContent=JSON.stringify(result,null,2);
  notify("Local tool run completed.");
  await loadAgentRuns();
 }catch(error){notify(error.message,true);}
});
$("#refresh-agents").addEventListener("click",()=>loadAgentRuns().catch(error=>notify(error.message,true)));
$("#agent-run-limit").addEventListener("change",()=>loadAgentRuns().catch(error=>notify(error.message,true)));
$("#export-agent-runs").addEventListener("click",exportAgentRunsCsv);
$("#export-agent-runs-json").addEventListener("click",exportAgentRunsJson);
$("#agent-run-query").addEventListener("input",renderAgentRuns);
$("#agent-run-status-filter").addEventListener("change",renderAgentRuns);
$("#agent-run-profile-filter").addEventListener("change",renderAgentRuns);
$("#agent-run-date-from").addEventListener("change",renderAgentRuns);
$("#agent-run-date-to").addEventListener("change",renderAgentRuns);
$("#agent-run-sort").addEventListener("change",renderAgentRuns);
$("#agent-run-clear-filters").addEventListener("click",()=>{
 $("#agent-run-query").value="";
 $("#agent-run-status-filter").value="all";
 $("#agent-run-profile-filter").value="all";
 $("#agent-run-date-from").value="";
 $("#agent-run-date-to").value="";
 $("#agent-run-sort").value="recent";
 renderAgentRuns();
});
$("#refresh-memory").addEventListener("click",()=>loadMemory().catch(error=>notify(error.message,true)));
$("#proposal-status-filter").addEventListener("change",()=>{proposalCursorStack=[null];loadMemory().catch(error=>notify(error.message,true));});
$("#memory-status-filter").addEventListener("change",()=>{memoryCursorStack=[null];loadMemory().catch(error=>notify(error.message,true));});
$("#proposal-prev").addEventListener("click",()=>{if(proposalCursorStack.length>1){proposalCursorStack.pop();loadMemory().catch(error=>notify(error.message,true));}});
$("#proposal-next").addEventListener("click",()=>{if(proposalNextCursor){proposalCursorStack.push(proposalNextCursor);loadMemory().catch(error=>notify(error.message,true));}});
$("#memory-prev").addEventListener("click",()=>{if(memoryCursorStack.length>1){memoryCursorStack.pop();loadMemory().catch(error=>notify(error.message,true));}});
$("#memory-next").addEventListener("click",()=>{if(memoryNextCursor){memoryCursorStack.push(memoryNextCursor);loadMemory().catch(error=>notify(error.message,true));}});
$("#refresh-security").addEventListener("click",()=>loadSecurity().catch(error=>notify(error.message,true)));
$("#export-workspace").addEventListener("click",()=>downloadWorkspaceExport());
$("#revoke-other-sessions").addEventListener("click",async()=>{
 if(!window.confirm("Sign out every other active browser session? This browser will remain signed in."))return;
 try{const result=await api("/auth/sessions/others",{method:"DELETE"});notify("Revoked "+result.revoked+" other session(s).");await loadSecurity();}catch(error){notify(error.message,true);}
});
$("#password-change-form").addEventListener("submit",async event=>{
 event.preventDefault();
 const next=$("#new-password").value;
 if(next!==$("#confirm-new-password").value){notify("The new passwords do not match.",true);return;}
 try{
  invalidateAuthSession();
  await api("/auth/password",{method:"POST",body:JSON.stringify({current_password:$("#current-password").value,new_password:next})});
  csrfToken=null;clearRememberedWorkspaceTab();$("#password-change-form").reset();setSignedIn(false);notify("Password changed. All sessions were revoked. Sign in with the new password.");
 }catch(error){notify(error.message,true);}
});
const rememberedTabStorageKey="humanity-one-active-tab";
const workspaceTabNames=new Set(["overview","notes","documents","memory","agents","security","members"]);
function readRememberedWorkspaceTab(){
 try{const tab=sessionStorage.getItem(rememberedTabStorageKey);return workspaceTabNames.has(tab)?tab:"overview";}
 catch{return "overview";}
}
function clearRememberedWorkspaceTab(){
 try{sessionStorage.removeItem(rememberedTabStorageKey);}catch{}
}
function setActiveWorkspaceTab(tab,{persist=true,loadContent=true}={}){
 if(!workspaceTabNames.has(tab))return;
 document.querySelectorAll(".tab").forEach(item=>{const active=item.dataset.tab===tab;item.classList.toggle("active",active);if(active)item.setAttribute("aria-current","page");else item.removeAttribute("aria-current");});
 document.querySelectorAll(".tab-panel").forEach(panel=>panel.classList.toggle("hidden",panel.id!=="tab-"+tab));
 if(persist){try{sessionStorage.setItem(rememberedTabStorageKey,tab);}catch{}}
 if(!loadContent)return;
 if(tab==="memory")loadMemory().catch(error=>notify(error.message,true));
 if(tab==="agents")loadAgents().catch(error=>notify(error.message,true));
 if(tab==="documents")loadDocuments().catch(error=>notify(error.message,true));
 if(tab==="notes")loadNotes().catch(error=>notify(error.message,true));
 if(tab==="security")loadSecurity().catch(error=>notify(error.message,true));
 if(tab==="members")loadPeopleAccess();
}
document.querySelectorAll("[data-tab],[data-open-tab]").forEach(button=>button.addEventListener("click",()=>setActiveWorkspaceTab(button.dataset.tab||button.dataset.openTab)));
const workspaceTabNavigation=document.querySelector(".tabs");
workspaceTabNavigation.addEventListener("keydown",event=>{
 if(event.altKey||event.ctrlKey||event.metaKey)return;
 const current=event.target instanceof Element?event.target.closest("[data-tab]"):null;
 if(!current||!workspaceTabNavigation.contains(current))return;
 const tabs=Array.from(workspaceTabNavigation.querySelectorAll("[data-tab]"));
 const index=tabs.indexOf(current);
 let nextIndex;
 if(event.key==="ArrowRight")nextIndex=(index+1)%tabs.length;
 else if(event.key==="ArrowLeft")nextIndex=(index-1+tabs.length)%tabs.length;
 else if(event.key==="Home")nextIndex=0;
 else if(event.key==="End")nextIndex=tabs.length-1;
 else return;
 event.preventDefault();
 const next=tabs[nextIndex];
 next.focus();
 setActiveWorkspaceTab(next.dataset.tab);
});
setSignedIn(false);
})();
