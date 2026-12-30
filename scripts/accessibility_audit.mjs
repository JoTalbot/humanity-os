import { createHash } from "node:crypto";
import { chromium } from "playwright";
import { readFile } from "node:fs/promises";

const baseURL = process.env.HUMANITY_OS_BASE_URL ?? "http://127.0.0.1:8765";
const password = process.env.HUMANITY_OS_A11Y_PASSWORD;
if (!password) throw new Error("HUMANITY_OS_A11Y_PASSWORD is required");

const axeSource = await readFile("node_modules/axe-core/axe.min.js", "utf8");
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 900 },
  colorScheme: "dark",
  timezoneId: "America/Los_Angeles"
});
const page = await context.newPage();
const failures = [];

async function audit(label) {
  const theme = page.locator("#theme-mode");
  for (const mode of ["light", "dark"]) {
    await theme.selectOption(mode);
    await page.locator("#status-message").evaluate((element) => {
      element.style.transition = "none";
      element.style.opacity = "1";
    });
    const result = await page.evaluate(async () => {
      const report = await axe.run(document, {
        runOnly: {
          type: "tag",
          values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
        }
      });
      return {
        violations: report.violations.map((violation) => ({
          id: violation.id,
          impact: violation.impact,
          description: violation.description,
          nodes: violation.nodes.map((node) => ({
            target: node.target,
            summary: node.failureSummary
          }))
        })),
        passes: report.passes.length,
        incomplete: report.incomplete.map((item) => ({
          id: item.id,
          impact: item.impact,
          description: item.description,
          nodes: item.nodes.map((node) => ({
            target: node.target,
            summary: node.failureSummary,
            checks: {
              any: node.any.map((check) => ({
                id: check.id,
                message: check.message,
                relatedTargets: (check.relatedNodes ?? []).map((related) => related.target)
              })),
              all: node.all.map((check) => ({
                id: check.id,
                message: check.message,
                relatedTargets: (check.relatedNodes ?? []).map((related) => related.target)
              })),
              none: node.none.map((check) => ({
                id: check.id,
                message: check.message,
                relatedTargets: (check.relatedNodes ?? []).map((related) => related.target)
              }))
            }
          }))
        }))
      };
    });
    const screen = `${label}-${mode}`;
    console.log(JSON.stringify({ screen, passes: result.passes, incomplete: result.incomplete }));
    for (const violation of result.violations) {
      failures.push({ screen, ...violation });
      console.error(JSON.stringify({ screen, ...violation }));
    }
  }
}

async function verifyPasswordVisibility(fieldId) {
  const input = page.locator("#" + fieldId);
  const toggle = page.locator('button[aria-controls="' + fieldId + '"]');
  if (await input.getAttribute("type") !== "password" ||
      await toggle.count() !== 1 ||
      await toggle.getAttribute("aria-pressed") !== "false" ||
      await toggle.getAttribute("aria-label") !== "Password visibility" ||
      await toggle.innerText() !== "Password visibility") {
    throw new Error("Password visibility control is missing or has an invalid initial state for " + fieldId + ".");
  }
  await toggle.click();
  if (await input.getAttribute("type") !== "text" ||
      await toggle.getAttribute("aria-pressed") !== "true" ||
      await toggle.getAttribute("aria-label") !== "Password visibility" ||
      await toggle.innerText() !== "Password visibility") {
    throw new Error("Password visibility toggle did not reveal the field with a stable accessible name for " + fieldId + ".");
  }
  await toggle.click();
  if (await input.getAttribute("type") !== "password" ||
      await toggle.getAttribute("aria-pressed") !== "false" ||
      await toggle.getAttribute("aria-label") !== "Password visibility") {
    throw new Error("Password visibility toggle did not restore masking for " + fieldId + ".");
  }
}

async function verifyPasswordVisibilityControls() {
  await verifyPasswordVisibility("password");
  await page.locator("#invite-accept-panel").evaluate(element => element.classList.remove("hidden"));
  await verifyPasswordVisibility("invite-password");
  await page.locator("#invite-accept-panel").evaluate(element => element.classList.add("hidden"));
  console.log("Browser password visibility regression passed: stable toggle name and pressed state across sign-in and invitation fields.");
}

async function verifyThemeModes() {
  const theme = page.locator("#theme-mode");
  const background = () => page.locator("body").evaluate(
    (element) => getComputedStyle(element).backgroundColor
  );
  const expectBackground = async (expected, mode, preference) => {
    const actual = await background();
    if (actual !== expected) {
      failures.push({
        screen: "theme",
        id: "computed-theme-background",
        impact: "serious",
        mode,
        preference,
        expected,
        actual
      });
    }
  };

  await page.emulateMedia({ colorScheme: "dark" });
  await theme.selectOption("system");
  await expectBackground("rgb(17, 23, 20)", "system", "dark");
  await theme.focus();
  const focusStyle = await theme.evaluate((element) => {
    const style = getComputedStyle(element);
    return {
      focused: document.activeElement === element,
      outlineStyle: style.outlineStyle,
      outlineWidth: style.outlineWidth
    };
  });
  if (!focusStyle.focused || focusStyle.outlineStyle === "none" || focusStyle.outlineWidth === "0px") {
    failures.push({ screen: "theme", id: "keyboard-focus", impact: "serious", ...focusStyle });
  }

  await page.keyboard.press("ArrowDown");
  if (await theme.inputValue() !== "light") {
    failures.push({ screen: "theme", id: "keyboard-select-light", impact: "serious" });
  }
  await expectBackground("rgb(244, 245, 242)", "light", "dark");

  await page.keyboard.press("ArrowDown");
  if (await theme.inputValue() !== "dark") {
    failures.push({ screen: "theme", id: "keyboard-select-dark", impact: "serious" });
  }
  await expectBackground("rgb(17, 23, 20)", "dark", "dark");

  await page.keyboard.press("Home");
  if (await theme.inputValue() !== "system") {
    failures.push({ screen: "theme", id: "keyboard-return-system", impact: "serious" });
  }
  await page.emulateMedia({ colorScheme: "light" });
  await expectBackground("rgb(244, 245, 242)", "system", "light");

  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  if (await theme.inputValue() !== "dark") {
    failures.push({ screen: "theme", id: "keyboard-dark-overrides-light-os", impact: "serious" });
  }
  await expectBackground("rgb(17, 23, 20)", "dark", "light");

  await theme.selectOption("system");
  await page.setViewportSize({ width: 320, height: 740 });
  const mobileLayout = await page.evaluate(() => {
    const control = document.querySelector("#theme-mode");
    const rect = control.getBoundingClientRect();
    return {
      viewportWidth: document.documentElement.clientWidth,
      documentWidth: document.documentElement.scrollWidth,
      controlLeft: rect.left,
      controlRight: rect.right,
      controlVisible: rect.width > 0 && rect.height > 0
    };
  });
  if (
    mobileLayout.documentWidth > mobileLayout.viewportWidth ||
    mobileLayout.controlLeft < 0 ||
    mobileLayout.controlRight > mobileLayout.viewportWidth ||
    !mobileLayout.controlVisible
  ) {
    failures.push({ screen: "theme-mobile", id: "theme-control-reflow", impact: "serious", ...mobileLayout });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  console.log("Browser theme acceptance passed: System follows OS preference; Light/Dark override it; keyboard focus/selection and 320px mobile reflow checked.");
}


async function verifyWorkspaceTabArrowNavigation() {
  const tabs = page.locator(".tabs [data-tab]");
  await page.locator('[data-tab="overview"]').focus();
  await page.keyboard.press("ArrowRight");
  if (!(await page.locator("#tab-notes").isVisible()) ||
      !(await page.locator('[data-tab="notes"]').evaluate(element => document.activeElement === element))) {
    throw new Error("ArrowRight did not focus and activate the next workspace section.");
  }
  await page.keyboard.press("ArrowRight");
  if (!(await page.locator("#tab-documents").isVisible())) {
    throw new Error("Repeated ArrowRight did not advance to Documents.");
  }
  await page.keyboard.press("Home");
  if (!(await page.locator("#tab-overview").isVisible()) ||
      !(await page.locator('[data-tab="overview"]').evaluate(element => document.activeElement === element))) {
    throw new Error("Home did not return focus and activation to Overview.");
  }
  await page.keyboard.press("End");
  if (!(await page.locator("#tab-members").isVisible())) {
    throw new Error("End did not focus and activate the last workspace section.");
  }
  await page.keyboard.press("ArrowLeft");
  if (!(await page.locator("#tab-security").isVisible())) {
    throw new Error("ArrowLeft did not move backward from the last workspace section.");
  }
  await page.locator('[data-tab="overview"]').click();
  console.log("Browser workspace navigation regression passed: ArrowLeft/ArrowRight wrap; Home/End select boundaries and activate sections.");
}


async function verifyNotesSearchShortcut() {
  const overview = page.locator("#tab-overview");
  const notes = page.locator("#tab-notes");
  const search = page.locator("#note-search");
  const shortcuts = [["Control+k", "Ctrl+K"], ["Meta+k", "⌘K"]];

  for (const [shortcut, label] of shortcuts) {
    if (!(await overview.isVisible())) {
      throw new Error(`${label} navigation must start from the Overview tab.`);
    }
    await search.evaluate(element => { element.value = "select this search text"; });
    await page.keyboard.press(shortcut);
    const selection = await search.evaluate(element => ({
      focused: document.activeElement === element,
      start: element.selectionStart,
      end: element.selectionEnd,
      length: element.value.length
    }));
    if (!(await notes.isVisible()) || !selection.focused ||
        selection.start !== 0 || selection.end !== selection.length) {
      throw new Error(`${label} did not navigate Overview → Notes and select the complete search value: ${JSON.stringify(selection)}.`);
    }
    await page.locator('[data-tab="overview"]').click();
  }

  const fixtures = [
    ["input", "shortcut-fixture-input", "keep input"],
    ["textarea", "shortcut-fixture-textarea", "keep textarea"],
    ["select", "shortcut-fixture-select", "keep select"],
    ["contenteditable", "shortcut-fixture-editable", "keep editable"]
  ];
  await page.evaluate(() => {
    const root = document.createElement("div");
    root.id = "shortcut-editable-fixtures";
    root.innerHTML = '<input id="shortcut-fixture-input" value="keep input"><textarea id="shortcut-fixture-textarea">keep textarea</textarea><select id="shortcut-fixture-select"><option selected>keep select</option></select><div id="shortcut-fixture-editable" contenteditable="true" tabindex="0">keep editable</div>';
    document.body.append(root);
  });
  for (const [kind, id, expected] of fixtures) {
    const field = page.locator(`#${id}`);
    await field.focus();
    for (const [shortcut, label] of shortcuts) {
      await page.keyboard.press(shortcut);
      const actual = await field.evaluate(element =>
        element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement
          ? element.value
          : element.textContent
      );
      if (actual !== expected || !(await field.evaluate(element => document.activeElement === element))) {
        throw new Error(`${label} interrupted input in editable ${kind}.`);
      }
    }
  }
  await page.locator("#shortcut-editable-fixtures").evaluate(element => element.remove());

  await page.locator('[data-tab="overview"]').focus();
  await page.keyboard.press("Control+Alt+k");
  if (!(await overview.isVisible())) {
    throw new Error("Alt+Ctrl+K must not navigate away from Overview.");
  }

  for (const [label, init] of [
    ["repeated", { repeat: true }],
    ["IME composition", { isComposing: true }],
    ["already handled", { defaultPrevented: true }]
  ]) {
    await page.evaluate(({ init }) => {
      const event = new KeyboardEvent("keydown", {
        key: "k", ctrlKey: true, bubbles: true, cancelable: true, ...init
      });
      if (init.defaultPrevented) {
        KeyboardEvent.prototype.preventDefault.call(event);
      }
      let preventedDuringDispatch = false;
      Object.defineProperty(event, "preventDefault", {
        configurable: true,
        value: () => {
          preventedDuringDispatch = true;
          KeyboardEvent.prototype.preventDefault.call(event);
        }
      });
      document.dispatchEvent(event);
      window.__shortcutGuardPrevented = preventedDuringDispatch;
    }, { init });
    if (!(await overview.isVisible())) {
      throw new Error(`Ctrl+K during ${label} must not navigate away from Overview.`);
    }
    if (await page.evaluate(() => window.__shortcutGuardPrevented)) {
      throw new Error(`The Notes shortcut must not call preventDefault() for ${label} events.`);
    }
  }
  console.log("Browser keyboard shortcut regression passed: Ctrl+K and ⌘K navigate and select Notes search; editable, Alt-modified, repeated, IME-composition and already-handled events are ignored.");
}



async function verifyDocumentsSearchShortcut() {
  const overview = page.locator("#tab-overview");
  const documents = page.locator("#tab-documents");
  const search = page.locator("#document-query");
  const form = page.locator("#document-search-form");
  const shortcuts = [["Control+Shift+k", "Ctrl+Shift+K"], ["Meta+Shift+k", "⌘+Shift+K"]];
  await form.evaluate(element => {
    element.addEventListener("submit", () => {
      window.__documentsShortcutSubmitCount = (window.__documentsShortcutSubmitCount ?? 0) + 1;
    });
  });
  await page.evaluate(() => { window.__documentsShortcutSubmitCount = 0; });

  for (const [shortcut, label] of shortcuts) {
    if (!(await overview.isVisible())) {
      throw new Error(`${label} navigation must start from the Overview tab.`);
    }
    await page.locator('[data-tab="overview"]').focus();
    await search.evaluate(element => { element.value = "select this document query"; });
    await page.keyboard.press(shortcut);
    const selection = await search.evaluate(element => ({
      focused: document.activeElement === element,
      start: element.selectionStart,
      end: element.selectionEnd,
      length: element.value.length,
      value: element.value
    }));
    if (!(await documents.isVisible()) || !selection.focused ||
        selection.start !== 0 || selection.end !== selection.length ||
        selection.value !== "select this document query") {
      throw new Error(`${label} did not navigate to Documents and select the unchanged query: ${JSON.stringify(selection)}.`);
    }
    if (await page.evaluate(() => window.__documentsShortcutSubmitCount) !== 0) {
      throw new Error(`${label} submitted the document search instead of only focusing it.`);
    }
    await page.locator('[data-tab="overview"]').click();
  }

  const fixtures = [
    ["input", "documents-shortcut-input", "keep input"],
    ["textarea", "documents-shortcut-textarea", "keep textarea"],
    ["select", "documents-shortcut-select", "keep select"],
    ["contenteditable", "documents-shortcut-editable", "keep editable"]
  ];
  await page.evaluate(() => {
    const root = document.createElement("div");
    root.id = "documents-shortcut-editable-fixtures";
    root.innerHTML = '<input id="documents-shortcut-input" value="keep input"><textarea id="documents-shortcut-textarea">keep textarea</textarea><select id="documents-shortcut-select"><option selected>keep select</option></select><div id="documents-shortcut-editable" contenteditable="true" tabindex="0">keep editable</div>';
    document.body.append(root);
  });
  for (const [kind, id, expected] of fixtures) {
    const field = page.locator(`#${id}`);
    await field.focus();
    for (const [shortcut, label] of shortcuts) {
      await page.keyboard.press(shortcut);
      const actual = await field.evaluate(element =>
        element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement
          ? element.value
          : element.textContent
      );
      if (actual !== expected || !(await field.evaluate(element => document.activeElement === element))) {
        throw new Error(`${label} interrupted input in editable ${kind}.`);
      }
    }
  }
  await page.locator("#documents-shortcut-editable-fixtures").evaluate(element => element.remove());

  await page.locator('[data-tab="overview"]').focus();
  await page.keyboard.press("Control+k");
  if (!(await page.locator("#tab-notes").isVisible()) || await documents.isVisible()) {
    throw new Error("Ctrl+K without Shift must retain the existing Notes shortcut and must not open Documents.");
  }

  await page.locator('[data-tab="overview"]').click();
  await page.locator('[data-tab="overview"]').focus();
  await page.keyboard.press("Control+Alt+Shift+k");
  if (!(await overview.isVisible())) {
    throw new Error("Alt-modified Ctrl+Shift+K must not navigate away from Overview.");
  }

  for (const [label, init] of [
    ["repeated", { repeat: true }],
    ["IME composition", { isComposing: true }],
    ["already handled", { defaultPrevented: true }]
  ]) {
    await page.evaluate(({ init }) => {
      const event = new KeyboardEvent("keydown", {
        key: "k", ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true, ...init
      });
      if (init.defaultPrevented) {
        KeyboardEvent.prototype.preventDefault.call(event);
      }
      let preventedDuringDispatch = false;
      Object.defineProperty(event, "preventDefault", {
        configurable: true,
        value: () => {
          preventedDuringDispatch = true;
          KeyboardEvent.prototype.preventDefault.call(event);
        }
      });
      document.dispatchEvent(event);
      window.__documentsShortcutGuardPrevented = preventedDuringDispatch;
    }, { init });
    if (!(await overview.isVisible())) {
      throw new Error(`Ctrl+Shift+K during ${label} must not navigate away from Overview.`);
    }
    if (await page.evaluate(() => window.__documentsShortcutGuardPrevented)) {
      throw new Error(`The Documents shortcut must not call preventDefault() for ${label} events.`);
    }
  }
  console.log("Browser Documents shortcut regression passed: Ctrl+Shift+K and ⌘+Shift+K focus/select without submitting; editable, wrong-modifier, repeated, IME-composition and already-handled events are ignored.");
}


async function verifyNotesSearchClear() {
  await page.route("**/v1/knowledge?*", async route => {
    const url = new URL(route.request().url());
    const cursor = url.searchParams.get("cursor");
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], next_cursor: cursor ? "page-three" : "page-two" })
    });
  });
  await page.locator('[data-tab="notes"]').click();
  const search = page.locator("#note-search");
  const clear = page.locator("#clear-note-search");
  const next = page.locator("#notes-next");
  if (!(await clear.isDisabled())) throw new Error("Clear search must start disabled when the query is empty.");
  await page.waitForFunction(() => !document.querySelector("#notes-next")?.disabled);
  const pageTwoRequest = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge" && url.searchParams.get("cursor") === "page-two";
  });
  await next.click();
  await pageTwoRequest;
  // Network response completion precedes the application render continuation.
  // Wait for the rendered page boundary before typing to avoid racing that state update.
  await page.waitForFunction(() =>
    document.querySelector("#notes-page")?.textContent === "Page 2" &&
    !document.querySelector("#notes-next")?.disabled
  );
  await search.fill("   ");
  if (await search.inputValue() !== "   ") {
    throw new Error("The browser did not preserve the whitespace-only search value.");
  }
  // Whitespace normalizes to the already-empty query, so it must not issue
  // a redundant page-two request. Wait for the control state, not the network.
  await page.waitForFunction(() =>
    document.querySelector("#clear-note-search")?.disabled === false &&
    document.querySelector("#notes-page")?.textContent === "Page 2"
  );
  if (await clear.isDisabled()) throw new Error("Clear search must remain available for whitespace-only input.");
  const clearedRequest = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge" && response.request().method() === "GET" &&
      !url.searchParams.has("q") && !url.searchParams.has("cursor");
  });
  await clear.click();
  await clearedRequest;
  // The response can arrive before loadNotes() finishes updating the DOM.
  await page.waitForFunction(() => document.querySelector("#notes-page")?.textContent === "Page 1");
  if (await search.inputValue() !== "" || !(await clear.isDisabled()) ||
      !(await search.evaluate(element => document.activeElement === element)) ||
      (await page.locator("#notes-page").textContent()) !== "Page 1") {
    throw new Error("Clear search did not reset whitespace-only input, pagination, and keyboard focus.");
  }
  await page.unroute("**/v1/knowledge?*");
  console.log("Browser Notes search regression passed: clear resets whitespace-only queries, keyset pagination, and keyboard focus.");
}


async function verifyRememberedWorkspaceTab() {
  await page.locator('[data-tab="documents"]').click();
  await page.locator("#tab-documents").waitFor({ state: "visible" });
  const savedTab = await page.evaluate(() => sessionStorage.getItem("humanity-one-active-tab"));
  if (savedTab !== "documents") {
    throw new Error("Selecting Documents did not save the active section in tab-scoped UI state.");
  }

  await page.reload({ waitUntil: "networkidle" });
  await page.locator("#login-view").waitFor({ state: "visible" });
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  await page.addScriptTag({ content: axeSource });
  if (!(await page.locator("#tab-documents").isVisible())) {
    throw new Error("The last selected workspace section was not restored after reload and sign-in.");
  }

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  const clearedTab = await page.evaluate(() => sessionStorage.getItem("humanity-one-active-tab"));
  if (clearedTab !== null) {
    throw new Error("Sign-out did not clear the remembered workspace section.");
  }

  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  if (!(await page.locator("#tab-overview").isVisible())) {
    throw new Error("A new sign-in inherited the previous session's workspace section.");
  }

  await page.locator('[data-tab="documents"]').click();
  await page.locator("#tab-documents").waitFor({ state: "visible" });
  await page.locator('[data-tab="security"]').click();
  await page.locator("#tab-security").waitFor({ state: "visible" });
  await page.route("**/auth/password", route => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: "{}",
  }));
  await page.locator("#current-password").fill(password);
  await page.locator("#new-password").fill("HumanityOsBrowserAudit!2026");
  await page.locator("#confirm-new-password").fill("HumanityOsBrowserAudit!2026");
  await page.locator("#password-change-form button[type='submit']").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  const afterPasswordChange = await page.evaluate(() => sessionStorage.getItem("humanity-one-active-tab"));
  if (afterPasswordChange !== null) {
    throw new Error("Password-change sign-out did not clear the remembered workspace section.");
  }
  await page.unroute("**/auth/password");
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  if (!(await page.locator("#tab-overview").isVisible())) {
    throw new Error("A password-change sign-out retained the previous workspace section.");
  }
  await page.addScriptTag({ content: axeSource });
  console.log("Browser workspace-tab regression passed: reload restore, explicit sign-out, and password-change cleanup.");
}


async function verifySourceClipboard() {
  const filename = "clipboard-regression-fixture.txt";
  const passage = "Clipboard regression source passage with traceable provenance.";
  await page.locator("#document-filename").fill(filename);
  await page.locator("#document-content").fill(passage);
  const createResponsePromise = page.waitForResponse(response =>
    response.url().includes("/v1/documents") && response.request().method() === "POST"
  );
  await page.locator("#document-form button[type='submit']").click();
  const createdDocument = await (await createResponsePromise).json();
  if (!createdDocument.id) throw new Error("Clipboard fixture document was not created with an ID.");
  const expectedRange = `characters 0–${passage.length}`;
  const documentCard = page.locator("#documents-list article").filter({ hasText: filename });
  await documentCard.waitFor({ state: "visible" });
  await documentCard.getByRole("button", { name: "Open source" }).click();
  const sourceViewer = page.locator("#document-source-view");
  await sourceViewer.waitFor({ state: "visible" });
  const copyReferenceButton = sourceViewer.getByRole("button", { name: "Copy document reference" });
  const copyButton = sourceViewer.getByRole("button", { name: "Copy passage & source" });

  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async (value) => { window.__clipboardPayload = value; } }
    });
  });
  await copyReferenceButton.click();
  const copiedReference = await page.evaluate(() => window.__clipboardPayload);
  const sourceMeta = await page.locator("#source-view-meta").innerText();
  const expectedMediaType = sourceMeta.split(" · ")[0];
  if (!copiedReference || !copiedReference.includes(filename) ||
      !copiedReference.includes(`Document ID: ${createdDocument.id}`) ||
      !copiedReference.includes(`SHA-256: ${createdDocument.content_hash}`) ||
      !copiedReference.includes(`Media type: ${expectedMediaType}`)) {
    throw new Error("Document reference copy omitted stable identity or metadata.");
  }
  if (!(await page.locator("#status-message").innerText()).includes("Document reference copied.")) {
    throw new Error("Document reference copy status was not announced.");
  }
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async () => { throw new Error("Clipboard permission denied by test."); } }
    });
  });
  await copyReferenceButton.click();
  if (!(await page.locator("#status-message").innerText()).includes("Clipboard permission denied by test.") ||
      !(await sourceViewer.isVisible())) {
    throw new Error("Document reference clipboard denial did not preserve the source viewer.");
  }
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async (value) => { window.__clipboardPayload = value; } }
    });
  });
  await copyButton.click();
  const copied = await page.evaluate(() => window.__clipboardPayload);
  if (!createdDocument.content_hash) {
    throw new Error("Clipboard fixture document did not return its SHA-256 content hash.");
  }
  if (!copied || !copied.includes(passage) || !copied.includes(filename) ||
      !copied.includes(`document ${createdDocument.id}`) ||
      !copied.includes(`SHA-256 ${createdDocument.content_hash}`) || !copied.includes(expectedRange)) {
    throw new Error("Clipboard success did not preserve passage and source provenance.");
  }
  if (!(await page.locator("#status-message").innerText()).includes("Source passage and citation copied.")) {
    throw new Error("Clipboard success status was not announced.");
  }

  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async () => { throw new Error("Clipboard permission denied by test."); } }
    });
  });
  await copyButton.click();
  const deniedStatus = await page.locator("#status-message").innerText();
  if (!deniedStatus.includes("Clipboard permission denied by test.") || !(await sourceViewer.isVisible())) {
    throw new Error("Clipboard permission denial did not preserve the open source viewer.");
  }

  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  });
  await copyButton.click();
  const unavailableStatus = await page.locator("#status-message").innerText();
  if (!unavailableStatus.includes("Clipboard access is unavailable in this browser context.") ||
      !(await sourceViewer.isVisible())) {
    throw new Error("Unavailable Clipboard API did not preserve the open source viewer.");
  }
  console.log("Browser clipboard regression passed: provenance copy, permission denial and unavailable API.");
}

async function verifyNoteClipboard() {
  const title = "Clipboard note regression fixture";
  const content = "Copying a note should preserve its exact title and body.";
  await page.locator('[data-tab="notes"]').click();
  await page.locator("#tab-notes").waitFor({ state: "visible" });
  await page.locator("#note-form").waitFor({ state: "visible" });
  await page.locator("#note-title").fill(title);
  await page.locator("#note-content").fill(content);
  const createResponsePromise = page.waitForResponse(response =>
    response.url().includes("/v1/knowledge") && response.request().method() === "POST"
  );
  await page.locator("#note-form button[type='submit']").click();
  await createResponsePromise;
  const noteCard = page.locator("#notes-list article").filter({ hasText: title });
  await noteCard.waitFor({ state: "visible" });
  await page.evaluate(() => {
    const createObjectURL = URL.createObjectURL.bind(URL);
    URL.createObjectURL = blob => {
      blob.text().then(value => { window.__noteDownloadPayload = value; });
      return createObjectURL(blob);
    };
  });
  const downloadPromise = page.waitForEvent("download");
  await noteCard.getByRole("button", { name: "Download Markdown" }).click();
  const download = await downloadPromise;
  await page.waitForFunction(() => typeof window.__noteDownloadPayload === "string");
  const downloadedText = await page.evaluate(() => window.__noteDownloadPayload);
  if (download.suggestedFilename() !== "Clipboard-note-regression-fixture.md" ||
      downloadedText !== "# " + title + "\n\n" + content + "\n" ||
      !(await page.locator("#status-message").innerText()).includes("Markdown note downloaded.")) {
    throw new Error("Markdown download did not preserve the exact note content, safe filename, or success status.");
  }
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async value => { window.__noteClipboardPayload = value; } } });
  });
  await noteCard.getByRole("button", { name: "Copy note" }).click();
  const copied = await page.evaluate(() => window.__noteClipboardPayload);
  if (copied !== title + "\n\n" + content || !(await page.locator("#status-message").innerText()).includes("Note copied.")) {
    throw new Error("Copy note did not preserve the exact title and body or announce success.");
  }
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async () => { throw new Error("Clipboard permission denied by test."); } } });
  });
  await noteCard.getByRole("button", { name: "Copy note" }).click();
  if (!(await page.locator("#status-message").innerText()).includes("Clipboard permission denied by test.") || !(await noteCard.isVisible())) {
    throw new Error("Clipboard denial did not preserve the Notes list.");
  }
  await page.evaluate(() => { Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined }); });
  await noteCard.getByRole("button", { name: "Copy note" }).click();
  if (!(await page.locator("#status-message").innerText()).includes("Clipboard access is unavailable in this browser context.") || !(await noteCard.isVisible())) {
    throw new Error("Unavailable Clipboard API did not preserve the Notes list.");
  }
  await page.route("**/v1/knowledge/*/revisions?limit=100", async route => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([{
        revision: 3,
        actor: "owner",
        created_at: "2026-12-24T16:00:00Z",
        change_reason: "Historical edit",
        snapshot: { kind: "observation", title: "Revision / snapshot", content: "Historical body, preserved exactly.", visibility: "private" }
      }])
    });
  });
  await noteCard.getByRole("button", { name: "History" }).click();
  const revisionCard = page.locator("#note-history-list article").filter({ hasText: "Revision 3 · owner" });
  await revisionCard.waitFor({ state: "visible" });
  await page.evaluate(() => { window.__noteDownloadPayload = undefined; });
  const revisionDownloadPromise = page.waitForEvent("download");
  await revisionCard.getByRole("button", { name: "Download revision Markdown" }).click();
  const revisionDownload = await revisionDownloadPromise;
  await page.waitForFunction(() => typeof window.__noteDownloadPayload === "string");
  const revisionText = await page.evaluate(() => window.__noteDownloadPayload);
  const expectedRevisionText = "# Revision / snapshot\n\n- Revision: 3\n- Actor: owner\n- Created: 2026-12-24T16:00:00Z\n- Change reason: Historical edit\n\nHistorical body, preserved exactly.\n";
  const revisionFilename = revisionDownload.suggestedFilename();
  const revisionStatus = await page.locator("#status-message").innerText();
  if (revisionFilename !== "Revision-snapshot-revision-3.md") {
    throw new Error("Revision Markdown filename mismatch: " + revisionFilename);
  }
  if (revisionText !== expectedRevisionText) {
    throw new Error("Revision Markdown payload did not match the exact historical snapshot and metadata.");
  }
  if (!revisionStatus.includes("Revision Markdown downloaded.")) {
    throw new Error("Revision Markdown success announcement was missing.");
  }
  const restoreButton = revisionCard.getByRole("button", { name: "Restore this revision" });
  const cancelledDialog = page.waitForEvent("dialog");
  const cancelledClick = restoreButton.click();
  await (await cancelledDialog).dismiss();
  await cancelledClick;
  let restoreRequests = 0;
  let restoredPayload = null;
  const restoreRouteHandler = async route => {
    if (route.request().method() !== "PUT") return route.continue();
    restoreRequests += 1;
    restoredPayload = route.request().postDataJSON();
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ id: "note-1" }) });
  };
  await page.route("**/v1/knowledge/*", restoreRouteHandler);
  const acceptedDialog = page.waitForEvent("dialog");
  const acceptedClick = restoreButton.click();
  await (await acceptedDialog).accept();
  await acceptedClick;
  await page.waitForFunction(() => document.querySelector("#status-message").textContent.includes("Revision restored as a new immutable revision."));
  if (restoreRequests !== 1 || JSON.stringify(restoredPayload) !== JSON.stringify({
    kind: "observation", title: "Revision / snapshot", content: "Historical body, preserved exactly.", visibility: "private"
  })) {
    throw new Error("Revision restore did not submit the exact historical snapshot once after confirmation.");
  }
  await page.unroute("**/v1/knowledge/*", restoreRouteHandler);
  await page.unroute("**/v1/knowledge/*/revisions?limit=100");
  console.log("Browser Notes clipboard and revision history regression passed: exact export, restore confirmation/cancellation and exact restore payload.");
}

async function verifyWorkspaceExportDownload() {
  const fixture = {
    format: "humanity-os-workspace",
    schema_version: "1.5.0",
    exported_at: "2026-12-24T18:00:00Z",
    integrity: { algorithm: "sha256", digest: "fixture-digest" },
    knowledge: [{ id: "private-note", content: "Private workspace export fixture." }]
  };
  // Deliberately non-canonical whitespace and key order prove the download does not parse/re-serialize JSON.
  const exportBody = '{\n  "knowledge" : [{"content":"Private workspace export fixture.","id":"private-note"}],\n  "integrity" : {"digest":"fixture-digest","algorithm":"sha256"},\n  "exported_at" : "2026-12-24T18:00:00Z",\n  "schema_version" : "1.5.0",\n  "format" : "humanity-os-workspace"\n}\n';
  let requests = 0;
  let failExport = false;
  await page.route("**/v1/workspace/export", async route => {
    requests += 1;
    if (route.request().method() !== "GET") throw new Error("Workspace export must use GET.");
    if (failExport) {
      await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Export temporarily unavailable." }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/json", headers: { "cache-control": "no-store" }, body: exportBody });
  });
  await page.evaluate(() => {
    const createObjectURL = URL.createObjectURL.bind(URL);
    URL.createObjectURL = blob => {
      blob.text().then(value => { window.__workspaceExportPayload = value; });
      return createObjectURL(blob);
    };
  });
  const downloadPromise = page.waitForEvent("download");
  await page.locator("#export-workspace").click();
  const download = await downloadPromise;
  await page.waitForFunction(() => typeof window.__workspaceExportPayload === "string");
  const payload = await page.evaluate(() => window.__workspaceExportPayload);
  const parsed = JSON.parse(payload);
  if (requests !== 1 || download.suggestedFilename() !== "humanity-os-workspace-export.json" ||
      payload !== exportBody ||
      parsed.integrity.digest !== fixture.integrity.digest ||
      parsed.knowledge[0].content !== fixture.knowledge[0].content ||
      !(await page.locator("#status-message").innerText()).includes("Workspace backup downloaded.")) {
    throw new Error("Workspace export download changed the exact response body, filename, or success announcement.");
  }
  failExport = true;
  let unexpectedDownload = false;
  page.once("download", () => { unexpectedDownload = true; });
  await page.locator("#export-workspace").click();
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Export temporarily unavailable.");
  await page.waitForTimeout(100);
  if (unexpectedDownload || (await page.locator("#status-message").innerText()).includes("Workspace backup downloaded.")) {
    throw new Error("A failed workspace export emitted a download or success announcement.");
  }
  if (requests !== 2) throw new Error("Workspace export did not make exactly one request per attempt.");
  await page.unroute("**/v1/workspace/export");
  console.log("Browser workspace export regression passed: exact response-body bytes, filename, success status, and failed-response/no-download handling.");
}

async function verifyNotesHistoryRace() {
  const search = page.locator("#note-search");
  await page.route("**/v1/knowledge?*", async route => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          { id: "history-alpha", title: "History alpha fixture", content: "Alpha body", kind: "observation", visibility: "private", revision: 1 },
          { id: "history-beta", title: "History beta fixture", content: "Beta body", kind: "observation", visibility: "private", revision: 1 }
        ],
        next_cursor: null
      })
    });
  });
  // Set the query without scheduling the debounced input handler, then re-enter
  // Notes to invoke loadNotes() synchronously and establish deterministic fixtures.
  await search.evaluate(element => { element.value = "history race fixture"; });
  const listResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge" && url.searchParams.get("q") === "history race fixture";
  });
  await page.locator('[data-tab="notes"]').click();
  if (!(await listResponse).ok()) throw new Error("Could not establish Notes history race fixtures.");

  const captured = [];
  const capturedWorkspaceIds = [];
  const releases = [];
  const waitForCaptured = count => new Promise((resolve, reject) => {
    const deadline = Date.now() + 5000;
    const poll = () => {
      if (captured.length >= count) { resolve(); return; }
      if (Date.now() >= deadline) {
        reject(new Error("Timed out waiting for Notes history request " + count + "; captured " + captured.length + "."));
        return;
      }
      setTimeout(poll, 10);
    };
    poll();
  });
  await page.route("**/v1/knowledge/*/revisions?limit=100", async route => {
    const recordId = new URL(route.request().url()).pathname.split("/")[3];
    const requestIndex = captured.length;
    captured.push(recordId);
    capturedWorkspaceIds.push(route.request().headers()["x-humanity-workspace"] || null);
    await new Promise(resolve => { releases[requestIndex] = resolve; });
    const staleError = requestIndex === 2 && recordId === "history-alpha";
    const isBeta = recordId === "history-beta";
    await route.fulfill({
      status: staleError ? 503 : 200,
      contentType: "application/json",
      body: JSON.stringify(staleError ? { error: "Stale history fixture failure" } : [{
        revision: isBeta ? 7 : 3,
        actor: isBeta ? "beta-owner" : "alpha-owner",
        created_at: "2026-12-25T12:00:00Z",
        change_reason: "Race fixture",
        snapshot: { title: isBeta ? "Beta history selected" : "Alpha history stale", content: isBeta ? "Beta history body" : "Alpha history body" }
      }])
    });
  });

  const cards = page.locator("#notes-list article");
  const historyList = page.locator("#note-history-list");
  const historyPanel = page.locator("#note-history-panel");
  await cards.nth(0).getByRole("button", { name: "History" }).click();
  await waitForCaptured(1);
  await cards.nth(1).getByRole("button", { name: "History" }).click();
  await waitForCaptured(2);
  const firstSelectedResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-beta/revisions" && response.status() === 200;
  });
  releases[1]();
  await firstSelectedResponse;
  await historyList.getByText("Revision 7 · beta-owner", { exact: true }).waitFor();
  const firstStaleResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-alpha/revisions" && response.status() === 200;
  });
  releases[0]();
  await firstStaleResponse;
  let selectedHistory = await historyList.getByText("Revision 7 · beta-owner", { exact: true }).count();
  let staleHistory = await historyList.getByText("Revision 3 · alpha-owner", { exact: true }).count();
  if (!selectedHistory || staleHistory) {
    throw new Error("History response for the earlier note replaced the selected note history.");
  }

  await cards.nth(0).getByRole("button", { name: "History" }).click();
  await waitForCaptured(3);
  await cards.nth(1).getByRole("button", { name: "History" }).click();
  await waitForCaptured(4);
  const statusBox = page.locator("#status-message");
  const statusBeforeStaleError = await statusBox.textContent();
  const secondSelectedResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-beta/revisions" && response.status() === 200;
  });
  releases[3]();
  await secondSelectedResponse;
  await historyList.getByText("Revision 7 · beta-owner", { exact: true }).waitFor();
  const staleErrorResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-alpha/revisions" && response.status() === 503;
  });
  releases[2]();
  await staleErrorResponse;
  selectedHistory = await historyList.getByText("Revision 7 · beta-owner", { exact: true }).count();
  staleHistory = await historyList.getByText("Revision 3 · alpha-owner", { exact: true }).count();
  const statusAfterStaleError = await statusBox.textContent();
  if (!selectedHistory || staleHistory || statusAfterStaleError !== statusBeforeStaleError) {
    throw new Error("A stale history error changed the selected history or displayed an obsolete error.");
  }

  // Closing History while its request is pending must invalidate that response.
  await cards.nth(0).getByRole("button", { name: "History" }).click();
  await waitForCaptured(5);
  if (!(await historyPanel.isVisible())) {
    throw new Error("The History panel must remain visible and closable while its request is pending.");
  }
  const closeResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-alpha/revisions" && response.status() === 200;
  });
  await page.locator("#note-history-close").click();
  releases[4]();
  await closeResponse;
  if (await historyPanel.isVisible() || (await historyList.textContent()).includes("Revision ")) {
    throw new Error("A pending history response restored private content after the History panel was closed.");
  }

  // Leaving a workspace invalidates its pending History response. If the
  // account has multiple memberships, choose a different one; otherwise prove
  // the sole workspace is reselected after the epoch-changing sign-out.
  await cards.nth(0).getByRole("button", { name: "History" }).click();
  await waitForCaptured(6);
  const previousWorkspaceId = capturedWorkspaceIds[5] || await page.evaluate(async () => {
    const response = await fetch("/auth/session");
    return response.ok ? (await response.json()).workspace_id : null;
  });
  if (!previousWorkspaceId) throw new Error("Could not identify the workspace for the Notes history race fixture.");
  const workspaceStaleResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-alpha/revisions" && response.status() === 200;
  });
  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  releases[5]();
  await workspaceStaleResponse;
  if (await historyPanel.isVisible() || (await historyList.textContent()).includes("Revision 3 · alpha-owner")) {
    throw new Error("A history response from the signed-out workspace restored private History content.");
  }
  const signInSessionResponse = page.waitForResponse(response => new URL(response.url()).pathname === "/auth/session");
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  const firstSessionResponse = await signInSessionResponse;
  let selectedWorkspaceId = null;
  let switchedToAlternateWorkspace = false;
  if (firstSessionResponse.ok()) {
    selectedWorkspaceId = (await firstSessionResponse.json()).workspace_id;
  } else {
    await page.locator("#workspace-select-view").waitFor({ state: "visible" });
    const alternateWorkspaceId = await page.locator("#workspace-choice option").evaluateAll(options => {
      const alternate = options.find(option => option.value !== previousWorkspaceId);
      return alternate ? alternate.value : null;
    });
    if (!alternateWorkspaceId) {
      throw new Error("Multiple-workspace login did not offer an alternate workspace.");
    }
    await page.locator("#workspace-choice").selectOption(alternateWorkspaceId);
    const selectedSessionResponse = page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === "/auth/session" && response.ok();
    });
    await page.locator("#workspace-select-form button[type='submit']").click();
    const selectedSession = await selectedSessionResponse;
    if (!selectedSession.ok()) throw new Error("The selected alternate workspace could not be unlocked.");
    selectedWorkspaceId = (await selectedSession.json()).workspace_id;
    switchedToAlternateWorkspace = true;
  }
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  if (!selectedWorkspaceId) throw new Error("The login flow did not resolve a selected workspace.");
  if (switchedToAlternateWorkspace && selectedWorkspaceId === previousWorkspaceId) {
    throw new Error("The workspace chooser did not switch to a distinct workspace.");
  }
  if (!switchedToAlternateWorkspace && selectedWorkspaceId !== previousWorkspaceId) {
    throw new Error("The single-workspace login did not reselect the original workspace.");
  }
  if (await historyPanel.isVisible() || (await historyList.textContent()).includes("Revision 3 · alpha-owner")) {
    throw new Error("A history response from the signed-out workspace restored private History content.");
  }
  const reloadedNotes = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge" && url.searchParams.get("q") === "history race fixture";
  });
  await page.locator('[data-tab="notes"]').click();
  await reloadedNotes;
  await cards.nth(0).waitFor({ state: "visible" });
  // Deleting the selected note must invalidate its in-flight history request.
  await cards.nth(0).getByRole("button", { name: "History" }).click();
  await waitForCaptured(7);
  page.once("dialog", dialog => dialog.accept());
  await page.route("**/v1/knowledge/history-alpha", route => route.fulfill({ status: 204, body: "" }));
  const deleteResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-alpha" && response.request().method() === "DELETE";
  });
  const refreshedNotes = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge" && url.searchParams.get("q") === "history race fixture";
  });
  await cards.nth(0).getByRole("button", { name: "Delete" }).click();
  if (!(await deleteResponse).ok()) throw new Error("Could not delete the selected Notes history fixture.");
  await refreshedNotes;
  const deletedHistoryResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge/history-alpha/revisions" && response.status() === 200;
  });
  releases[6]();
  await deletedHistoryResponse;
  if (await historyPanel.isVisible()) {
    throw new Error("A pending history response reopened the panel after its selected note was deleted.");
  }
  await page.unroute("**/v1/knowledge/history-alpha");
  await page.unroute("**/v1/knowledge/*/revisions?limit=100");
  await page.unroute("**/v1/knowledge?*");
  console.log("Browser Notes history regression passed: stale success/error, History close, workspace-change, and selected-note deletion invalidation.");
}

async function verifyNotesHistoryFilter() {
  await page.route("**/v1/knowledge?*", async route => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [
        { id: "history-filter-one", title: "Alpha planning", content: "Launch checklist for the first milestone", kind: "observation", visibility: "private", revision: 3 },
        { id: "history-filter-two", title: "Beta research", content: "Notes about the second experiment", kind: "observation", visibility: "private", revision: 2 }
      ], next_cursor: null })
    });
  });
  await page.locator('[data-tab="notes"]').click();
  await page.locator("#notes-list").getByText("Alpha planning", { exact: true }).waitFor();
  await page.route("**/v1/knowledge/history-filter-one/revisions?limit=100", async route => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        { revision: 88, actor: "jo", created_at: "2026-12-25T12:00:00Z", change_reason: "Edited checklist", snapshot: { title: "Alpha planning", content: "Launch checklist for the first milestone" } },
        { revision: 2, actor: "reviewer", created_at: "2026-12-24T12:00:00Z", change_reason: "Added research notes", snapshot: { title: "Beta experiment", content: "Second experiment results" } },
        { revision: 1, actor: "jo", created_at: "2026-12-23T12:00:00Z", change_reason: "Initial draft", snapshot: { title: "Alpha draft", content: "Initial launch outline" } }
      ])
    });
  });
  await page.locator("#notes-list article").filter({ hasText: "Alpha planning" }).getByRole("button", { name: "History" }).click();
  await page.locator("#note-history-count").waitFor();
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 3 of 3 loaded revisions");
  const filter = page.locator("#note-history-filter");
  await filter.fill("88");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 1 of 3 loaded revisions");
  if (await page.locator("#note-history-list").getByText("Revision 88 · jo", { exact: true }).count() !== 1) throw new Error("Revision history filter did not match the revision number.");
  await filter.fill("reviewer");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 1 of 3 loaded revisions");
  if (await page.locator("#note-history-list").getByText("Revision 2 · reviewer", { exact: true }).count() !== 1) throw new Error("Revision history filter did not match the actor.");
  await filter.fill("2026-12-24T12:00:00Z");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 1 of 3 loaded revisions");
  if (await page.locator("#note-history-list").getByText("Revision 2 · reviewer", { exact: true }).count() !== 1) throw new Error("Revision history filter did not match the timestamp.");
  await filter.fill("Beta experiment");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 1 of 3 loaded revisions");
  if (await page.locator("#note-history-list").getByText("Revision 2 · reviewer", { exact: true }).count() !== 1) throw new Error("Revision history filter did not match the snapshot title.");
  await filter.fill("experiment");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 1 of 3 loaded revisions");
  if (await page.locator("#note-history-list").getByText("Revision 2 · reviewer", { exact: true }).count() !== 1) throw new Error("Revision history filter did not match snapshot content.");
  if (await page.locator("#note-history-list").getByText("Revision 88 · jo", { exact: true }).count() !== 0) throw new Error("Revision history filter retained a non-matching revision.");
  await filter.fill("edited checklist");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 1 of 3 loaded revisions");
  await filter.fill("no such revision");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 0 of 3 loaded revisions");
  await page.locator("#note-history-list").getByText("No revisions match this filter.", { exact: true }).waitFor();
  await filter.fill("");
  await page.waitForFunction(() => document.querySelector("#note-history-count")?.textContent === "Showing 3 of 3 loaded revisions");
  await page.unroute("**/v1/knowledge/history-filter-one/revisions?limit=100");
  await page.unroute("**/v1/knowledge?*");
  console.log("Browser Notes revision-history filter regression passed: revision number, actor, timestamp, snapshot title/content, change reason, empty state, and reset.");
}


async function verifyDocumentLibraryFilters() {
  let documentListRequests = 0;
  const requestedCursors = [];
  const documentListRequestUrls = [];
  const fixtures = [
    { id: "filter-alpha-pdf", filename: "Alpha-Report.PDF", character_count: 120, chunk_count: 2, media_type: "application/pdf", content_hash: "a".repeat(64) },
    { id: "filter-beta-docx", filename: "Beta-Research.docx", character_count: 240, chunk_count: 3, media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", content_hash: "=1+1" },
    { id: "filter-gamma-md", filename: "Gamma-Notes.md", character_count: 80, chunk_count: 1, media_type: "text/markdown", content_hash: "c".repeat(64) },
    { id: "filter-delta-txt", filename: "Delta-Log.txt", character_count: 60, chunk_count: 1, media_type: "text/plain", content_hash: "d".repeat(64) }
  ];
  await page.route("**/v1/documents?*", async route => {
    documentListRequests += 1;
    documentListRequestUrls.push(route.request().url());
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    requestedCursors.push(cursor);
    const payload = cursor === "document-page-2"
      ? { items: [{ id: "filter-page-two", filename: "Page-Two.txt", character_count: 10, chunk_count: 1, media_type: "text/plain", content_hash: "e".repeat(64) }], next_cursor: null }
      : { items: fixtures, next_cursor: "document-page-2" };
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload) });
  });
  await page.locator('[data-tab="documents"]').click();
  await page.locator("#documents-list").getByText("Alpha-Report.PDF", { exact: true }).waitFor();
  const requestsAfterInitialLoad = documentListRequests;
  if (requestsAfterInitialLoad !== 1) throw new Error("Opening the Documents tab did not issue exactly one library load.");
  const nextPage = page.locator("#document-library-next");
  if (!(await nextPage.isEnabled())) throw new Error("Document library did not expose the server-provided next cursor.");
  await nextPage.click();
  await page.locator("#documents-list").getByText("Page-Two.txt", { exact: true }).waitFor();
  if (await page.locator("#document-library-page").innerText() !== "Page 2" ||
      requestedCursors[1] !== "document-page-2") {
    throw new Error("Document pagination did not request and render the next cursor page.");
  }
  await page.locator("#document-library-prev").click();
  await page.locator("#documents-list").getByText("Alpha-Report.PDF", { exact: true }).waitFor();
  if (await page.locator("#document-library-page").innerText() !== "Page 1" ||
      requestedCursors[2] !== null) {
    throw new Error("Document previous-page navigation did not restore the first cursor.");
  }
  if (documentListRequests !== 3) throw new Error("Document pagination made an unexpected number of requests.");
  const requestsAfterPagination = documentListRequests;
  const query = page.locator("#document-library-query");
  const type = page.locator("#document-library-type");
  await query.fill("ALPHA");
  await page.waitForFunction(() => document.querySelector("#document-library-count")?.textContent.startsWith("1 of 4"));
  if (await page.locator("#documents-list article").count() !== 1) throw new Error("Filename filter did not match case-insensitively.");
  await query.fill("");
  await type.selectOption("pdf");
  await page.waitForFunction(() => document.querySelector("#document-library-count")?.textContent.startsWith("1 of 4"));
  if (await page.locator("#documents-list").getByText("Alpha-Report.PDF", { exact: true }).count() !== 1) throw new Error("PDF filter returned the wrong document.");
  await type.selectOption("docx");
  if (await page.locator("#documents-list").getByText("Beta-Research.docx", { exact: true }).count() !== 1) throw new Error("DOCX filter returned the wrong document.");
  await type.selectOption("text");
  if (await page.locator("#documents-list article").count() !== 2) throw new Error("TXT/Markdown filter did not include both supported text extensions.");
  await query.fill("no-such-file");
  await page.locator("#documents-list").getByText("No documents match these filters on this page.", { exact: true }).waitFor();
  if (await page.locator("#documents-list article").count() !== 0) throw new Error("Combined filename/type filters retained non-matching documents.");
  await query.fill("");
  await type.selectOption("all");
  if (await page.locator("#documents-list article").count() !== 4) throw new Error("Resetting document filters did not restore the loaded library.");
  const sort = page.locator("#document-library-sort");
  await sort.selectOption("name-asc");
  let names = await page.locator("#documents-list article").allTextContents();
  if (!names[0].includes("Alpha-Report.PDF") || !names[1].includes("Beta-Research.docx") || !names[2].includes("Delta-Log.txt") || !names[3].includes("Gamma-Notes.md")) throw new Error("Name A-Z sort returned an unexpected order.");
  await sort.selectOption("name-desc");
  names = await page.locator("#documents-list article").allTextContents();
  if (!names[0].includes("Gamma-Notes.md") || !names[3].includes("Alpha-Report.PDF")) throw new Error("Name Z-A sort returned an unexpected order.");
  await sort.selectOption("text-desc");
  names = await page.locator("#documents-list article").allTextContents();
  if (!names[0].includes("Beta-Research.docx") || !names[3].includes("Delta-Log.txt")) throw new Error("Most-text-first sort returned an unexpected order.");
  await sort.selectOption("recent");
  if (!((await page.locator("#documents-list article").first().textContent()).includes("Alpha-Report.PDF"))) throw new Error("Recent sort did not restore the API order.");
  if (documentListRequests !== requestsAfterPagination) throw new Error("Changing document filters or sorting unexpectedly issued a server request: " + documentListRequests + " total requests after pagination baseline " + requestsAfterPagination + "; URLs: " + JSON.stringify(documentListRequestUrls));
  const [csvDownload] = await Promise.all([page.waitForEvent("download"), page.locator("#export-document-library").click()]);
  if (!csvDownload.suggestedFilename().endsWith(".csv")) throw new Error("Document CSV export used an unexpected filename.");
  const csvPath = await csvDownload.path();
  const csv = await readFile(csvPath, "utf8");
  if (!csv.startsWith("\uFEFF") || !csv.includes('"id","filename","media_type","character_count","chunk_count","content_hash"')) throw new Error("Document CSV export is missing its UTF-8 BOM or expected headers.");
  if (!csv.includes('"\'=1+1"')) throw new Error("Document CSV export did not neutralize a spreadsheet formula prefix.");
  if (!csv.includes('"filter-alpha-pdf"') || !csv.includes('"Alpha-Report.PDF"')) throw new Error("Document CSV export omitted the currently loaded document rows.");
  await query.fill("no-such-file");
  if (!(await page.locator("#export-document-library").isDisabled())) throw new Error("Document CSV export remained enabled for an empty filtered result.");
  await query.fill("");
  await page.unroute("**/v1/documents?*");
  console.log("Browser document-library filter regression passed: case-insensitive filename, PDF/DOCX/TXT/Markdown types, combined empty state, reset, and local-only filtering, stable recent-order reset, name sorting, and text-length sorting.");
}

async function verifyNotesSearchRace() {
  await page.locator('[data-tab="notes"]').click();
  await page.waitForFunction(() => document.querySelector("#notes-page")?.textContent === "Page 1");
  async function capturePair(firstQuery, secondQuery, firstFailure = false) {
    const captured = [];
    const releases = new Map();
    const waitForCaptured = count => new Promise(resolve => {
      const poll = () => captured.length >= count ? resolve() : setTimeout(poll, 10);
      poll();
    });
    await page.route("**/v1/knowledge?*", async route => {
      const query = new URL(route.request().url()).searchParams.get("q");
      if (query !== firstQuery && query !== secondQuery) return route.continue();
      captured.push(query);
      await new Promise(resolve => releases.set(query, resolve));
      if (query === firstQuery && firstFailure) {
        await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Stale search request failed." }) });
        return;
      }
      const title = query === firstQuery ? "Alpha stale result" : "Beta current result";
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [{ id: query, title, content: "Body for " + query, kind: "observation", visibility: "private", revision: 1 }],
          next_cursor: null
        })
      });
    });
    const search = page.locator("#note-search");
    await search.fill(firstQuery);
    await waitForCaptured(1);
    await search.fill(secondQuery);
    await waitForCaptured(2);
    const notesList = page.locator("#notes-list");
    releases.get(secondQuery)();
    await notesList.getByText("Beta current result", { exact: true }).waitFor();
    const staleResponsePromise = page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === "/v1/knowledge" && url.searchParams.get("q") === firstQuery;
    });
    releases.get(firstQuery)();
    const staleResponse = await staleResponsePromise;
    await staleResponse.finished();
    // Let the fetch continuation and its render/status updates drain before asserting.
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const currentVisible = await notesList.getByText("Beta current result", { exact: true }).count();
    const staleVisible = await notesList.getByText("Alpha stale result", { exact: true }).count();
    if (!currentVisible || staleVisible) throw new Error("Out-of-order Notes search response replaced the latest query.");
    if (firstFailure && (await page.locator("#status-message").textContent()).includes("Stale search request failed.")) {
      throw new Error("Stale Notes search failure replaced the current results.");
    }
    await page.unroute("**/v1/knowledge?*");
  }
  await capturePair("alpha", "beta");
  await capturePair("gamma", "delta", true);
  console.log("Browser Notes search race regression passed: stale success and stale failure responses cannot replace the latest query.");
}


async function verifyNotesLocalSorting() {
  await page.locator('[data-tab="notes"]').click();
  const captured = [];
  await page.route("**/v1/knowledge?*", async route => {
    const url = new URL(route.request().url());
    if (url.searchParams.get("q") !== "sort-fixture") return route.continue();
    captured.push(url.searchParams.get("q"));
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          { id: "note-z", title: "Zulu note", content: "Zulu body", kind: "procedure", visibility: "private", revision: 1 },
          { id: "note-a", title: "Alpha note", content: "Alpha body", kind: "claim", visibility: "private", revision: 1 },
          { id: "note-b", title: "Beta note", content: "Beta body", kind: "observation", visibility: "private", revision: 1 }
        ],
        next_cursor: null
      })
    });
  });
  await page.locator("#note-search").fill("sort-fixture");
  await page.locator("#notes-list").getByText("Zulu note", { exact: true }).waitFor();
  const titles = async () => page.locator("#notes-list article .item-title").allTextContents();
  const sort = page.locator("#note-sort");
  await sort.selectOption("title-asc");
  let values = await titles();
  if (values[0] !== "Alpha note" || values[1] !== "Beta note" || values[2] !== "Zulu note") throw new Error("Notes title A-Z sort returned an unexpected order.");
  await sort.selectOption("title-desc");
  values = await titles();
  if (values[0] !== "Zulu note" || values[1] !== "Beta note" || values[2] !== "Alpha note") throw new Error("Notes title Z-A sort returned an unexpected order.");
  await sort.selectOption("kind-asc");
  values = await titles();
  if (values[0] !== "Alpha note" || values[1] !== "Beta note" || values[2] !== "Zulu note") throw new Error("Notes kind sort returned an unexpected order.");
  await sort.selectOption("recent");
  values = await titles();
  if (values[0] !== "Zulu note" || values[1] !== "Alpha note" || values[2] !== "Beta note") throw new Error("Resetting Notes sort did not preserve server order.");
  if (captured.length !== 1) throw new Error("Changing Notes sort issued additional network requests.");
  await page.unroute("**/v1/knowledge?*");
  console.log("Browser Notes sort regression passed: title ascending/descending, kind order, recent-order reset, and local-only sorting.");
}

async function verifyNotesBulkExport() {
  const filteredNotesResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/v1/knowledge" && url.searchParams.get("q") === "filtered phrase";
  });
  await page.locator("#note-search").fill("filtered phrase");
  if (!(await filteredNotesResponse).ok()) throw new Error("Could not establish the filtered Notes search fixture.");
  const requests = [];
  await page.route(/\/v1\/knowledge\?/, async route => {
    const url = new URL(route.request().url());
    requests.push({ query: url.searchParams.get("q"), cursor: url.searchParams.get("cursor") });
    if (requests.length === 1) {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        items: [{ id: "note-1", title: "First note", kind: "observation", visibility: "private", revision: 2, content: "Exact first note body." }],
        next_cursor: "cursor-page-two"
      }) });
    } else {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        items: [{ id: "note-2", title: "Second note", kind: "claim", visibility: "shared", revision: 4, content: "Exact second note body." }],
        next_cursor: null
      }) });
    }
  });
  await page.evaluate(() => {
    const createObjectURL = URL.createObjectURL.bind(URL);
    URL.createObjectURL = blob => {
      blob.text().then(value => { window.__notesBulkExportPayload = value; });
      return createObjectURL(blob);
    };
  });
  const downloadPromise = page.waitForEvent("download");
  await page.locator("#export-notes").click();
  const download = await downloadPromise;
  await page.waitForFunction(() => typeof window.__notesBulkExportPayload === "string");
  const payload = await page.evaluate(() => window.__notesBulkExportPayload);
  if (requests.length !== 2 ||
      requests[0].query !== "filtered phrase" || requests[0].cursor !== null ||
      requests[1].query !== "filtered phrase" || requests[1].cursor !== "cursor-page-two" ||
      !/^humanity-os-notes-\d{4}-\d{2}-\d{2}\.md$/.test(download.suggestedFilename()) ||
      !payload.includes("Exact first note body.") || !payload.includes("Exact second note body.") ||
      !payload.includes("- ID: note-1") || !payload.includes("- ID: note-2") ||
      !payload.includes("- Search: filtered phrase")) {
    throw new Error("Notes bulk export did not preserve the filtered two-page result, metadata, or filename.");
  }
  await page.unroute(/\/v1\/knowledge\?/);

  async function expectNoDownload(handler, expectedMessage, expectedRequests) {
    let requestCount = 0;
    let downloads = 0;
    const onDownload = () => { downloads += 1; };
    page.on("download", onDownload);
    await page.route(/\/v1\/knowledge\?/, async route => {
      requestCount += 1;
      await handler(route, requestCount);
    });
    await page.locator("#export-notes").click();
    await page.waitForFunction(message => document.querySelector("#status-message")?.textContent.includes(message), expectedMessage);
    await page.waitForTimeout(100);
    await page.unroute(/\/v1\/knowledge\?/);
    page.off("download", onDownload);
    if (downloads !== 0 || requestCount !== expectedRequests) {
      throw new Error("A failed Notes bulk export triggered a download or used an unexpected page count.");
    }
  }

  await expectNoDownload(async route => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      items: [{ id: "note-repeat", title: "Repeated cursor", kind: "observation", visibility: "private", revision: 1, content: "No file." }],
      next_cursor: "repeat-cursor"
    }) });
  }, "repeated cursor", 2);
  await expectNoDownload(async route => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: "malformed", next_cursor: null }) });
  }, "response was invalid", 1);
  await expectNoDownload(async (route, count) => {
    if (count === 1) {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        items: [{ id: "note-partial", title: "Partial", kind: "observation", visibility: "private", revision: 1, content: "Must not download." }],
        next_cursor: "failed-page"
      }) });
    } else {
      await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Notes page unavailable." }) });
    }
  }, "Notes page unavailable", 2);
  let releasePage;
  let signalRequest;
  const pendingPage = new Promise(resolve => { releasePage = resolve; });
  const requestStarted = new Promise(resolve => { signalRequest = resolve; });
  let switchDownloads = 0;
  const onSwitchDownload = () => { switchDownloads += 1; };
  page.on("download", onSwitchDownload);
  let switchRequestCount = 0;
  await page.route(/\/v1\/knowledge\?/, async route => {
    switchRequestCount += 1;
    if (switchRequestCount > 1) { await route.continue(); return; }
    signalRequest();
    await pendingPage;
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      items: [{ id: "note-switch", title: "Workspace switch", kind: "observation", visibility: "private", revision: 1, content: "Must not download after reselection." }],
      next_cursor: null
    }) });
  });
  await page.locator("#export-notes").click();
  await requestStarted;
  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (await page.locator("#workspace-select-view").isVisible()) {
    await page.locator("#workspace-select-form button[type='submit']").click();
  }
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  releasePage();
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent.includes("Workspace changed during export."));
  await page.waitForTimeout(100);
  await page.unroute(/\/v1\/knowledge\?/);
  page.off("download", onSwitchDownload);
  if (switchDownloads !== 0) throw new Error("A workspace switch-away-and-back emitted a partial Notes export.");
  console.log("Browser Notes bulk-export regression passed: filtered two-page export, exact note content/metadata, repeated-cursor, malformed-page, and later-page failure and workspace-reselection/no-download cases.");
}

async function verifyExtractedTextDownload() {
  const text = "First chunk contains an astral symbol 😀 and exact UTF-8.\nSecond chunk completes the verified source text.";
  const codePoints = Array.from(text);
  const astralIndex = codePoints.indexOf("😀");
  if (astralIndex < 0) throw new Error("The extracted-text fixture must contain an astral Unicode code point.");
  const splitAt = astralIndex + 1;
  const hash = createHash("sha256").update(text, "utf8").digest("hex");
  const chunks = [
    { id: "extracted-chunk-0", ordinal: 0, start_offset: 0, end_offset: splitAt, content: codePoints.slice(0, splitAt).join("") },
    { id: "extracted-chunk-1", ordinal: 1, start_offset: splitAt, end_offset: codePoints.length, content: codePoints.slice(splitAt).join("") }
  ];
  const fixture = { id: "extracted-text-download-fixture", filename: "../../private-report.pdf", media_type: "application/pdf", character_count: codePoints.length, chunk_count: chunks.length, content_hash: hash, chunks, source: { parser: "pypdf", parser_version: "fixture", page_count: 1, source_locators: [] } };
  await page.route("**/v1/documents?limit=30", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [fixture] }) }));
  await page.route("**/v1/documents/extracted-text-download-fixture", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fixture) }));
  await page.locator('[data-tab="documents"]').click();
  const card = page.locator("#documents-list article").filter({ hasText: fixture.filename });
  await card.waitFor({ state: "visible" });
  await card.getByRole("button", { name: "Open source" }).click();
  const viewer = page.locator("#document-source-view");
  await viewer.waitFor({ state: "visible" });
  const downloads = [];
  const onDownload = download => downloads.push(download);
  page.on("download", onDownload);
  const downloadPromise = page.waitForEvent("download");
  await viewer.getByRole("button", { name: "Download extracted text" }).click();
  const download = await downloadPromise;
  if (download.suggestedFilename() !== "private-report.extracted.txt") throw new Error("Extracted-text download did not sanitize the filename.");
  const stream = await download.createReadStream();
  if (!stream) throw new Error("Extracted-text download stream was unavailable.");
  const received = [];
  for await (const chunk of stream) received.push(chunk);
  if (!Buffer.concat(received).equals(Buffer.from(text, "utf8"))) throw new Error("Multi-chunk astral-Unicode reconstruction changed the exact UTF-8 bytes.");
  await page.waitForFunction(() => document.querySelector("#download-extracted-text")?.disabled === false);

  fixture.content_hash = "0".repeat(64);
  await card.getByRole("button", { name: "Open source" }).click();
  await viewer.waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#download-extracted-text")?.disabled === false);
  const downloadsBeforeMismatch = downloads.length;
  await viewer.getByRole("button", { name: "Download extracted text" }).click();
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent.includes("Extracted text integrity check failed"));
  await page.waitForFunction(() => document.querySelector("#download-extracted-text")?.disabled === false);
  await page.waitForTimeout(100);
  if (downloads.length !== downloadsBeforeMismatch) throw new Error("A hash mismatch emitted a download.");

  fixture.content_hash = hash;
  fixture.chunks[1] = { ...fixture.chunks[1], ordinal: 1, start_offset: splitAt - 1, content: "X" + fixture.chunks[1].content };
  await card.getByRole("button", { name: "Open source" }).click();
  await viewer.waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#download-extracted-text")?.disabled === false);
  const downloadsBeforeOverlap = downloads.length;
  await viewer.getByRole("button", { name: "Download extracted text" }).click();
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent.includes("Overlapping document chunks disagree"));
  await page.waitForFunction(() => document.querySelector("#download-extracted-text")?.disabled === false);
  await page.waitForTimeout(100);
  if (downloads.length !== downloadsBeforeOverlap) throw new Error("Conflicting overlapping chunks emitted a download.");

  page.off("download", onDownload);
  await page.unroute("**/v1/documents/extracted-text-download-fixture");
  await page.unroute("**/v1/documents?limit=30");
  console.log("Browser extracted-text regression passed: multi-chunk astral Unicode, exact UTF-8 bytes, safe filename, SHA-256 mismatch rejection, and conflicting-overlap rejection.");
}

async function verifyOriginalSourceDownload() {
  const payload = Buffer.from([0x25, 0x50, 0x44, 0x46, 0x2d, 0x00, 0x80, 0xff, 0x4f, 0x52, 0x49, 0x47, 0x49, 0x4e, 0x41, 0x4c]);
  const fixture = { id: "original-download-success-fixture", filename: "../../private-source.pdf", media_type: "application/pdf", character_count: 12, content_hash: "fixture-sha256", chunks: [], source: { parser: "pypdf", parser_version: "fixture", page_count: 1, source_locators: [] } };
  await page.route("**/v1/documents?limit=30", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [fixture] }) }));
  await page.route("**/v1/documents/original-download-success-fixture", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fixture) }));
  await page.route("**/v1/documents/original-download-success-fixture/source", route => route.fulfill({ status: 200, contentType: "application/pdf", body: payload }));
  await page.locator('[data-tab="documents"]').click();
  const card = page.locator("#documents-list article").filter({ hasText: fixture.filename });
  await card.waitFor({ state: "visible" });
  await card.getByRole("button", { name: "Open source" }).click();
  await page.locator("#document-source-view").waitFor({ state: "visible" });
  const responsePromise = page.waitForResponse(response => new URL(response.url()).pathname === "/v1/documents/original-download-success-fixture/source");
  const downloadPromise = page.waitForEvent("download");
  await page.locator("#download-original-source").click();
  const [response, download] = await Promise.all([responsePromise, downloadPromise]);
  if (!response.ok() || download.suggestedFilename() !== "private-source.pdf") throw new Error("Original-source download did not preserve success status and a safe final-component filename.");
  const stream = await download.createReadStream();
  if (!stream) throw new Error("Original-source download stream was unavailable.");
  const chunks = [];
  for await (const chunk of stream) chunks.push(chunk);
  if (!Buffer.concat(chunks).equals(payload)) throw new Error("Original-source download changed the original PDF bytes.");
  await page.unroute("**/v1/documents/original-download-success-fixture/source");
  await page.unroute("**/v1/documents/original-download-success-fixture");
  await page.unroute("**/v1/documents?limit=30");
  console.log("Browser original-source download regression passed: exact binary bytes and sanitized filename.");
}

async function verifyOriginalSourceDownloadSignOut() {
  const fixture = { id: "original-download-fixture", filename: "private-source.pdf", media_type: "application/pdf", character_count: 12, content_hash: "fixture-sha256", chunks: [], source: { parser: "pypdf", parser_version: "fixture", page_count: 1, source_locators: [] } };
  await page.route("**/v1/documents?limit=30", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [fixture] }) }));
  await page.route("**/v1/documents/original-download-fixture", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fixture) }));
  let releaseSource;
  const pendingSource = new Promise(resolve => { releaseSource = resolve; });
  let signalRequestStarted;
  const requestStarted = new Promise(resolve => { signalRequestStarted = resolve; });
  await page.route("**/v1/documents/original-download-fixture/source", async route => {
    signalRequestStarted();
    await pendingSource;
    await route.fulfill({ status: 200, contentType: "application/pdf", body: Buffer.from("%PDF-private-fixture") });
  });
  await page.locator('[data-tab="documents"]').click();
  const card = page.locator("#documents-list article").filter({ hasText: fixture.filename });
  await card.waitFor({ state: "visible" });
  await card.getByRole("button", { name: "Open source" }).click();
  await page.locator("#document-source-view").waitFor({ state: "visible" });
  await page.evaluate(() => {
    const originalBlob = Response.prototype.blob;
    window.__originalSourceBlobConsumed = false;
    Response.prototype.blob = async function() {
      const blob = await originalBlob.call(this);
      if (this.url.includes("/v1/documents/original-download-fixture/source")) window.__originalSourceBlobConsumed = true;
      return blob;
    };
  });
  const downloads = [];
  const onDownload = download => downloads.push(download);
  page.on("download", onDownload);
  await page.locator("#download-original-source").click();
  await requestStarted;
  await page.evaluate(() => {
    document.querySelector("#agent-run-date-from").value = "2026-12-29";
    document.querySelector("#agent-run-date-to").value = "2026-12-30";
  });
  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  const clearedAgentRunDates = await page.evaluate(() => ({
    from: document.querySelector("#agent-run-date-from")?.value,
    through: document.querySelector("#agent-run-date-to")?.value
  }));
  if (clearedAgentRunDates.from !== "" || clearedAgentRunDates.through !== "") {
    throw new Error("Sign-out retained agent-run date filters for the next session.");
  }
  const sourceResponse = page.waitForResponse(response => new URL(response.url()).pathname === "/v1/documents/original-download-fixture/source");
  releaseSource();
  await sourceResponse;
  await page.waitForFunction(() => window.__originalSourceBlobConsumed === true);
  page.off("download", onDownload);
  const status = await page.locator("#status-message").innerText();
  if (downloads.length !== 0 || status.includes("Original source downloaded.")) throw new Error("A pending original-source response triggered a private download after sign-out.");
  await page.unroute("**/v1/documents/original-download-fixture/source");
  await page.unroute("**/v1/documents/original-download-fixture");
  await page.unroute("**/v1/documents?limit=30");
  console.log("Browser original-source download regression passed: a response released after sign-out cannot download private source bytes or announce success.");
}

async function verifyDocumentSearchWorkspaceInvalidation() {
  await page.locator('[data-tab="documents"]').click();
  const query = page.locator("#document-query");
  await query.fill("private previous workspace search");
  let releaseSearch;
  let signalSearch;
  const pendingSearch = new Promise(resolve => { releaseSearch = resolve; });
  const searchStarted = new Promise(resolve => { signalSearch = resolve; });
  await page.route("**/v1/documents/search", async route => {
    signalSearch();
    await pendingSearch;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ items: [{
        filename: "PRIVATE SEARCH RESULT",
        excerpt: "PRIVATE SEARCH EXCERPT",
        document_id: "private-search-doc", chunk_id: "private-search-chunk",
        start_offset: 0, end_offset: 22
      }] })
    });
  });
  const searchResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/search"
  );
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await searchStarted;
  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  releaseSearch();
  const searchResponse = await searchResponsePromise;
  await searchResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if ((await page.locator("#document-results").innerText()).includes("PRIVATE SEARCH")) {
    throw new Error("A delayed document-search response restored previous-workspace results after sign-out.");
  }
  await page.unroute("**/v1/documents/search");

  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (await page.locator("#workspace-select-view").isVisible()) {
    await page.locator("#workspace-select-form button[type='submit']").click();
  }
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  await page.locator('[data-tab="documents"]').click();
  await query.fill("private previous workspace context");

  let releaseContext;
  let signalContext;
  const pendingContext = new Promise(resolve => { releaseContext = resolve; });
  const contextStarted = new Promise(resolve => { signalContext = resolve; });
  await page.route("**/v1/documents/context", async route => {
    signalContext();
    await pendingContext;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({
        context: "PRIVATE CONTEXT FROM THE PREVIOUS WORKSPACE",
        processing: { model_called: false, external_processing: false },
        passages: []
      })
    });
  });
  const contextResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/context"
  );
  await page.locator("#prepare-context").click();
  await contextStarted;
  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  releaseContext();
  const contextResponse = await contextResponsePromise;
  await contextResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if ((await page.locator("#context-results").innerText()).includes("PRIVATE CONTEXT")) {
    throw new Error("A delayed context response restored previous-workspace content after sign-out.");
  }
  await page.unroute("**/v1/documents/context");

  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (await page.locator("#workspace-select-view").isVisible()) {
    await page.locator("#workspace-select-form button[type='submit']").click();
  }
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  await page.locator('[data-tab="documents"]').click();
  await query.fill("older search query");
  let releaseChangedSearch;
  let signalChangedSearch;
  const pendingChangedSearch = new Promise(resolve => { releaseChangedSearch = resolve; });
  const changedSearchStarted = new Promise(resolve => { signalChangedSearch = resolve; });
  await page.route("**/v1/documents/search", async route => {
    signalChangedSearch();
    await pendingChangedSearch;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ items: [{
        filename: "STALE QUERY SEARCH RESULT",
        excerpt: "STALE QUERY SEARCH EXCERPT",
        document_id: "stale-query-doc", chunk_id: "stale-query-chunk",
        start_offset: 0, end_offset: 25
      }] })
    });
  });
  const changedSearchResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/search"
  );
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await changedSearchStarted;
  await query.fill("newer search query");
  if ((await page.locator("#document-results").innerText()).includes("STALE QUERY")) {
    throw new Error("Changing the document-search query did not immediately clear prior results.");
  }
  releaseChangedSearch();
  const changedSearchResponse = await changedSearchResponsePromise;
  await changedSearchResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if ((await page.locator("#document-results").innerText()).includes("STALE QUERY")) {
    throw new Error("A delayed document-search response restored results for an older query.");
  }
  await page.unroute("**/v1/documents/search");

  let releaseChangedContext;
  let signalChangedContext;
  const pendingChangedContext = new Promise(resolve => { releaseChangedContext = resolve; });
  const changedContextStarted = new Promise(resolve => { signalChangedContext = resolve; });
  await page.route("**/v1/documents/context", async route => {
    signalChangedContext();
    await pendingChangedContext;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({
        context: "STALE QUERY CONTEXT",
        processing: { model_called: false, external_processing: false },
        passages: []
      })
    });
  });
  const changedContextResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/context"
  );
  await page.locator("#prepare-context").click();
  await changedContextStarted;
  await query.fill("newest context query");
  if ((await page.locator("#context-results").innerText()).includes("STALE QUERY")) {
    throw new Error("Changing the context query did not immediately clear prior prepared context.");
  }
  releaseChangedContext();
  const changedContextResponse = await changedContextResponsePromise;
  await changedContextResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if ((await page.locator("#context-results").innerText()).includes("STALE QUERY")) {
    throw new Error("A delayed context response restored content for an older query.");
  }
  await page.unroute("**/v1/documents/context");
  // Exercise the distinct workspace-selection invalidation path when this
  // account has another membership available in the login chooser.
  const priorSession = await page.evaluate(async () => {
    const response = await fetch("/auth/session");
    return response.ok ? response.json() : null;
  });
  const previousWorkspaceId = priorSession?.workspace_id;
  if (!previousWorkspaceId) throw new Error("Could not identify the current workspace before the switch-race fixture.");
  await query.fill("pending search from previous workspace");
  let releaseWorkspaceSearch;
  let signalWorkspaceSearch;
  const pendingWorkspaceSearch = new Promise(resolve => { releaseWorkspaceSearch = resolve; });
  const workspaceSearchStarted = new Promise(resolve => { signalWorkspaceSearch = resolve; });
  await page.route("**/v1/documents/search", async route => {
    signalWorkspaceSearch();
    await pendingWorkspaceSearch;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ items: [{
        filename: "STALE WORKSPACE SEARCH RESULT",
        excerpt: "PRIVATE RESULT FROM PREVIOUS WORKSPACE",
        document_id: "stale-workspace-doc", chunk_id: "stale-workspace-chunk",
        start_offset: 0, end_offset: 30
      }] })
    });
  });
  const workspaceSearchResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/search"
  );
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await workspaceSearchStarted;
  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  const switchedSessionResponse = page.waitForResponse(response => new URL(response.url()).pathname === "/auth/session");
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  const initialSession = await switchedSessionResponse;
  let actualWorkspaceSwitch = false;
  if (!initialSession.ok()) {
    await page.locator("#workspace-select-view").waitFor({ state: "visible" });
    const alternateWorkspaceId = await page.locator("#workspace-choice option").evaluateAll(options => {
      const alternate = options.find(option => option.value && option.value !== previousWorkspaceId);
      return alternate ? alternate.value : null;
    });
    if (alternateWorkspaceId) {
      await page.locator("#workspace-choice").selectOption(alternateWorkspaceId);
      const selectedSessionResponse = page.waitForResponse(response =>
        new URL(response.url()).pathname === "/auth/session" && response.ok()
      );
      await page.locator("#workspace-select-form button[type='submit']").click();
      const selectedSession = await selectedSessionResponse;
      if (!selectedSession.ok()) throw new Error("Could not unlock the alternate workspace for the search-race fixture.");
      const selected = await selectedSession.json();
      actualWorkspaceSwitch = selected.workspace_id !== previousWorkspaceId;
    } else {
      await page.locator("#workspace-choice").selectOption({ index: 0 });
      const selectedSessionResponse = page.waitForResponse(response =>
        new URL(response.url()).pathname === "/auth/session" && response.ok()
      );
      await page.locator("#workspace-select-form button[type='submit']").click();
      await selectedSessionResponse;
    }
  }
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  releaseWorkspaceSearch();
  const workspaceSearchResponse = await workspaceSearchResponsePromise;
  await workspaceSearchResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if ((await page.locator("#document-results").innerText()).includes("STALE WORKSPACE")) {
    throw new Error("A delayed document-search response restored content after workspace selection changed.");
  }
  await page.unroute("**/v1/documents/search");
  if (actualWorkspaceSwitch) {
    console.log("Browser document-search/context regressions passed: delayed private results cannot repopulate after sign-out, query changes, and an actual workspace switch.");
  } else {
    console.log("Browser document-search/context regressions passed for sign-out and query changes; workspace-switch race NOT EXERCISED (no alternate workspace membership available).");
  }
}

async function verifyDocumentAnswerInvalidation() {
  await page.locator('[data-tab="documents"]').click();
  const query = page.locator("#document-query");
  const consent = page.locator("#provider-consent");
  const results = page.locator("#answer-results");
  await query.fill("older grounded answer query");
  await consent.check();
  await page.locator("#answer-submit").evaluate(button => { button.disabled = false; });

  let releaseChangedAnswer;
  let signalChangedAnswer;
  const pendingChangedAnswer = new Promise(resolve => { releaseChangedAnswer = resolve; });
  const changedAnswerStarted = new Promise(resolve => { signalChangedAnswer = resolve; });
  await page.route("**/v1/documents/answer", async route => {
    signalChangedAnswer();
    await pendingChangedAnswer;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({
        answer: "STALE GROUNDED ANSWER",
        provider: "fixture", model: "fixture",
        processing: { semantic_entailment_verified: true },
        citations: []
      })
    });
  });
  const changedAnswerResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/answer"
  );
  await page.locator("#answer-form").evaluate(form => form.requestSubmit());
  await changedAnswerStarted;
  await query.fill("new grounded answer query");
  if ((await results.innerText()).includes("STALE GROUNDED ANSWER") || await consent.isChecked()) {
    throw new Error("Changing the document query did not clear the prior answer and provider consent.");
  }
  releaseChangedAnswer();
  const changedAnswerResponse = await changedAnswerResponsePromise;
  await changedAnswerResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if ((await results.innerText()).includes("STALE GROUNDED ANSWER")) {
    throw new Error("A delayed grounded-answer response restored content for an older query.");
  }
  await page.unroute("**/v1/documents/answer");

  await query.fill("answer pending during sign-out");
  await consent.check();
  let releaseSignedOutAnswer;
  let signalSignedOutAnswer;
  const pendingSignedOutAnswer = new Promise(resolve => { releaseSignedOutAnswer = resolve; });
  const signedOutAnswerStarted = new Promise(resolve => { signalSignedOutAnswer = resolve; });
  await page.route("**/v1/documents/answer", async route => {
    signalSignedOutAnswer();
    await pendingSignedOutAnswer;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({
        answer: "STALE GROUNDED ANSWER AFTER SIGN-OUT",
        provider: "fixture", model: "fixture",
        processing: { semantic_entailment_verified: true },
        citations: []
      })
    });
  });
  const signedOutAnswerResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/answer"
  );
  await page.locator("#answer-form").evaluate(form => form.requestSubmit());
  await signedOutAnswerStarted;
  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  if (await consent.isChecked() || (await results.innerText()).includes("STALE GROUNDED ANSWER")) {
    throw new Error("Signing out did not clear grounded-answer content and provider consent.");
  }
  releaseSignedOutAnswer();
  const signedOutAnswerResponse = await signedOutAnswerResponsePromise;
  await signedOutAnswerResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if ((await results.innerText()).includes("STALE GROUNDED ANSWER")) {
    throw new Error("A delayed grounded-answer response restored private content after sign-out.");
  }
  await page.unroute("**/v1/documents/answer");

  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (await page.locator("#workspace-select-view").isVisible()) {
    await page.locator("#workspace-select-form button[type='submit']").click();
  }
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  console.log("Browser grounded-answer invalidation regressions passed: query changes and sign-out clear old answers/consent and discard delayed provider responses.");
}


async function verifyGroundedAnswerClipboard() {
  await page.locator('[data-tab="documents"]').click();
  await page.locator("#document-query").fill("clipboard citation fixture");
  await page.locator("#provider-consent").check();
  await page.locator("#answer-submit").evaluate(button => { button.disabled = false; });
  await page.route("**/v1/documents/answer", route => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      answer: "Grounded clipboard answer fixture.",
      provider: "fixture-provider",
      model: "fixture-model",
      processing: { semantic_entailment_verified: true },
      citations: [{
        citation_id: "cite|[1]",
        filename: "report|[final].pdf",
        document_id: "doc\u2028private",
        chunk_id: "chunk[2]",
        truncated: true,
        start_offset: 4,
        end_offset: 42
      }]
    })
  }));
  await page.evaluate(() => {
    window.__groundedClipboardWrites = [];
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async value => { window.__groundedClipboardWrites.push(value); } }
    });
  });
  await page.locator("#answer-form").evaluate(form => form.requestSubmit());
  const copyButton = page.getByRole("button", { name: "Copy answer with citations" });
  await copyButton.waitFor({ state: "visible" });
  await copyButton.click();
  await page.waitForFunction(() => window.__groundedClipboardWrites.length === 1);
  const copied = await page.evaluate(() => window.__groundedClipboardWrites[0]);
  for (const expected of [
    "Grounded clipboard answer fixture.",
    "cite\\|\\[1\\]",
    "report\\|\\[final\\].pdf",
    "doc private",
    "chunk\\[2\\]"
  ]) {
    if (!copied.includes(expected)) throw new Error("Copied grounded answer omitted or failed to escape citation metadata: " + expected);
  }
  const copyCitationButton = page.getByRole("button", { name: "Copy citation" });
  await copyCitationButton.waitFor({ state: "visible" });
  await copyCitationButton.click();
  await page.waitForFunction(() => window.__groundedClipboardWrites.length === 2);
  const copiedCitation = await page.evaluate(() => window.__groundedClipboardWrites[1]);
  for (const expected of [
    "[cite|[1]] report|[final].pdf",
    "(document doc private, chunk chunk[2]",
    "characters 4-42",
    "excerpt truncated"
  ]) {
    if (!copiedCitation.includes(expected)) {
      throw new Error("Copied individual citation omitted normalized source provenance: " + expected);
    }
  }
  if (/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(copiedCitation)) {
    throw new Error("Copied individual citation contains metadata-injected line breaks.");
  }
  await copyButton.focus();
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => window.__groundedClipboardWrites.length === 3);
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async () => { throw new Error("Clipboard permission denied."); } }
    });
  });
  await copyButton.click();
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Clipboard permission denied.");
  if (!(await page.locator("#answer-results").innerText()).includes("Grounded clipboard answer fixture.")) {
    throw new Error("Clipboard denial removed the rendered grounded answer.");
  }
  const downloadButton = page.getByRole("button", { name: "Download answer Markdown" });
  await page.evaluate(() => {
    window.__groundedDownloadOriginals = {
      createObjectURL: URL.createObjectURL,
      revokeObjectURL: URL.revokeObjectURL,
      anchorClick: HTMLAnchorElement.prototype.click
    };
    window.__groundedDownloadBlob = null;
    window.__groundedDownloadName = null;
    URL.createObjectURL = blob => { window.__groundedDownloadBlob = blob; return "blob:grounded-answer-fixture"; };
    URL.revokeObjectURL = () => {};
    HTMLAnchorElement.prototype.click = function () { window.__groundedDownloadName = this.download; };
  });
  await downloadButton.click();
  const downloaded = await page.evaluate(async () => ({
    name: window.__groundedDownloadName,
    type: window.__groundedDownloadBlob?.type,
    text: window.__groundedDownloadBlob ? await window.__groundedDownloadBlob.text() : ""
  }));
  if (!downloaded.name?.startsWith("humanity-os-grounded-answer-") || !downloaded.name.endsWith(".md")) {
    throw new Error("Grounded answer download did not use a safe Markdown filename.");
  }
  if (downloaded.type !== "text/markdown;charset=utf-8" ||
      !downloaded.text.includes("Grounded clipboard answer fixture.") ||
      !downloaded.text.includes("cite\\|\\[1\\]") ||
      !downloaded.text.includes("doc private")) {
    throw new Error("Downloaded grounded answer omitted its answer or escaped source citations.");
  }
  await page.evaluate(() => {
    URL.createObjectURL = window.__groundedDownloadOriginals.createObjectURL;
    URL.revokeObjectURL = window.__groundedDownloadOriginals.revokeObjectURL;
    HTMLAnchorElement.prototype.click = window.__groundedDownloadOriginals.anchorClick;
    delete window.__groundedDownloadOriginals;
    delete window.__groundedDownloadBlob;
    delete window.__groundedDownloadName;
  });
  await page.unroute("**/v1/documents/answer");
  console.log("Browser grounded-answer export regression passed: clipboard and Markdown download preserve escaped citation provenance and handle clipboard denial.");
}

async function verifyDocumentSourceWorkspaceInvalidation() {
  const fixture = {
    items: [{
      id: "source-race-doc", filename: "Private-Workspace-Source.pdf",
      character_count: 48, chunk_count: 1, media_type: "application/pdf",
      content_hash: "e".repeat(64)
    }]
  };
  await page.route("**/v1/documents?limit=30", route => route.fulfill({
    status: 200, contentType: "application/json", body: JSON.stringify(fixture)
  }));
  await page.locator('[data-tab="documents"]').click();
  await page.locator("#documents-list").getByText("Private-Workspace-Source.pdf", { exact: true }).waitFor();

  let releaseDetail;
  let signalDetail;
  const pendingDetail = new Promise(resolve => { releaseDetail = resolve; });
  const detailStarted = new Promise(resolve => { signalDetail = resolve; });
  await page.route("**/v1/documents/source-race-doc", async route => {
    signalDetail();
    await pendingDetail;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "source-race-doc", filename: "Private-Workspace-Source.pdf",
        media_type: "application/pdf", character_count: 48, content_hash: "e".repeat(64),
        source: {}, chunks: [{
          id: "source-race-chunk", ordinal: 0, start_offset: 0, end_offset: 48,
          content: "PRIVATE SOURCE FROM THE PREVIOUS WORKSPACE"
        }]
      })
    });
  });
  const staleResponsePromise = page.waitForResponse(response =>
    new URL(response.url()).pathname === "/v1/documents/source-race-doc"
  );
  await page.locator("#documents-list").getByRole("button", { name: "Open source" }).click();
  await detailStarted;
  const viewer = page.locator("#document-source-view");
  if (await viewer.isVisible()) throw new Error("A previous source viewer remained visible while a new source was loading.");

  await page.locator("#logout-button").click();
  await page.locator("#login-view").waitFor({ state: "visible" });
  releaseDetail();
  const staleResponse = await staleResponsePromise;
  await staleResponse.finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if (await viewer.isVisible() ||
      await page.locator("#source-view-title").textContent() !== "" ||
      await page.getByText("PRIVATE SOURCE FROM THE PREVIOUS WORKSPACE", { exact: true }).count() !== 0) {
    throw new Error("A delayed document source response repopulated private content after workspace invalidation.");
  }
  await page.unroute("**/v1/documents/source-race-doc");
  await page.unroute("**/v1/documents?limit=30");

  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (await page.locator("#workspace-select-view").isVisible()) {
    await page.locator("#workspace-select-form button[type='submit']").click();
  }
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  console.log("Browser document-source invalidation regression passed: delayed private source response cannot repopulate viewer after workspace selection is cleared.");
}

async function verifyBinaryDocumentUpload() {
  const input = page.locator("#document-binary-file");
  const button = page.locator("#upload-binary-document");
  const requests = [];
  let failNextRefresh = false;
  await page.route("**/v1/documents/file?*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push({ body: request.postDataBuffer(), contentType: request.headers()["content-type"], filename: url.searchParams.get("filename"), ocr: url.searchParams.get("ocr") ?? null });
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ id: "upload-fixture", filename: url.searchParams.get("filename") }) });
  });
  await page.route("**/v1/documents?limit=30", async route => {
    if (failNextRefresh) { failNextRefresh = false; await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "refresh unavailable" }) }); return; }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [] }) });
  });
  async function upload(name, mimeType, payload, ocr, failRefresh = false) {
    failNextRefresh = failRefresh;
    const expectedBytes = Buffer.isBuffer(payload) ? payload : Buffer.from(payload);
    await input.setInputFiles({ name, mimeType, buffer: expectedBytes });
    const ocrControl = page.locator("#document-ocr");
    if (name.endsWith(".pdf") && ocr) await ocrControl.check();
    if (name.endsWith(".docx") && await ocrControl.isChecked()) throw new Error("OCR remained selected for DOCX.");
    const responsePromise = page.waitForResponse(response => response.url().includes("/v1/documents/file?") && response.request().method() === "POST");
    await button.click();
    if (!(await responsePromise).ok()) throw new Error("Mocked binary upload failed.");
    const latest = requests.at(-1);
    if (!latest || latest.filename !== name || latest.contentType !== mimeType || !(latest.body instanceof Buffer) || !latest.body.equals(expectedBytes)) throw new Error("Binary upload changed bytes, MIME type, or filename.");
    const expectedOcr = name.endsWith(".pdf") && ocr ? "true" : null;
    if (latest.ocr !== expectedOcr) throw new Error("OCR was not limited to explicit PDF opt-in.");
    if (failRefresh) { await page.waitForFunction(() => document.querySelector("#status-message")?.textContent.includes("document list could not be refreshed")); if (await input.inputValue() !== "") throw new Error("Successful upload retained the selected file after refresh failure."); }
    else await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Source file uploaded and indexed locally.");
  }
  await upload("no-ocr.pdf", "application/pdf", "%PDF-no-ocr", false);
  await upload("with-ocr.pdf", "application/pdf", "%PDF-with-ocr", true);
  await upload("source.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", Buffer.from([0x00, 0x80, 0xff, 0x41, 0x0a, 0x00, 0xc3]), false);
  await upload("refresh-failure.pdf", "application/pdf", "%PDF-refresh-failure", false, true);
  if (requests.length !== 4) throw new Error("Unexpected binary upload request count.");
  await page.unroute("**/v1/documents/file?*");
  await page.unroute("**/v1/documents?limit=30");
  console.log("Browser PDF/DOCX upload regression passed: exact bytes, MIME type, filename, PDF-only OCR consent, and refresh failure.");
}


async function verifyAgentRunFilters() {
  let requests = 0;
  const requestedLimits = [];
  let failNext50 = true;
  const fixtures = [
    { id: "run-filter-101", agent_id: "researcher", tool_name: "knowledge.search", status: "completed", started_at: "2026-12-29T10:00:00Z", error_code: null },
    { id: "run-filter-102", agent_id: "curator", tool_name: "memory.propose", status: "failed", started_at: "2026-12-29T10:01:00Z", error_code: "provider_timeout", arguments: { secret: "PRIVATE_ARGUMENT_SENTINEL" }, result: "PRIVATE_RESULT_SENTINEL", trace: "PRIVATE_TRACE_SENTINEL", session_id: "PRIVATE_SESSION_SENTINEL" },
    { id: "run-filter-103", agent_id: "researcher", tool_name: "documents.search", status: "interrupted", started_at: "2026-12-29T10:02:00Z", error_code: "interrupted" },
    { id: "run-filter-104", agent_id: "researcher", tool_name: "knowledge.search", status: "completed", started_at: "2026-12-28T10:00:00Z", error_code: null },
    { id: "run-filter-105", agent_id: "researcher", tool_name: "knowledge.search", status: "completed", started_at: "2026-99-99T10:00:00Z", error_code: null },
    { id: "run-filter-106", agent_id: "researcher", tool_name: "knowledge.search", status: "completed", started_at: "2026-12-29xT10:00:00Z", error_code: null },
    { id: "run-filter-107", agent_id: "researcher", tool_name: "knowledge.search", status: "completed", started_at: "2026-12-29T00:30:00Z", error_code: null },
    { id: "run-filter-108", agent_id: "auditor", tool_name: "calendar.check", status: "completed", started_at: "2026-11-31T10:00:00Z", error_code: null },
    { id: "run-filter-109", agent_id: "auditor", tool_name: "calendar.check", status: "completed", started_at: "2026-11-30T10:00:00Z", error_code: null },
    { id: "run-filter-110", agent_id: "auditor", tool_name: "calendar.check", status: "completed", started_at: "2026-12-01T10:00:00Z", error_code: null }
  ];
  await page.route("**/v1/agents/runs**", async route => {
    requests += 1;
    const limit = new URL(route.request().url()).searchParams.get("limit");
    requestedLimits.push(limit);
    if (limit === "50" && failNext50) {
      failNext50 = false;
      await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Synthetic run-history outage" }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: fixtures }) });
  });
  await page.locator('[data-tab="agents"]').click();
  await page.locator("#agent-run-query").fill("");
  await page.locator("#agent-run-status-filter").selectOption("all");
  await page.locator("#agent-run-profile-filter").selectOption("all");
  await page.locator("#agent-run-date-from").fill("");
  await page.locator("#agent-run-date-to").fill("");
  await page.locator("#agent-run-sort").selectOption("recent");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 10 of 10 loaded runs (latest 30).");
  if (requests !== 1) throw new Error("Default agent-run limit did not issue exactly one request.");
  const loadLimit = page.locator("#agent-run-limit");
  await loadLimit.selectOption("50");
  await page.waitForFunction(() => document.querySelector("#agent-run-limit")?.value === "30" && document.querySelector("#agent-run-count")?.textContent === "Showing 10 of 10 loaded runs (latest 30).");
  if (requests !== 2) throw new Error("Failed 50-run request did not restore the last successful limit.");
  await page.locator("#agent-runs").getByText("researcher · knowledge.search", { exact: true }).first().waitFor();
  if (await page.locator("#export-agent-runs").isDisabled()) throw new Error("Failed limit change discarded the last successful run history.");
  await loadLimit.selectOption("50");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 10 of 10 loaded runs (latest 50).");
  if (requests !== 3) throw new Error("Retrying 50 runs did not issue exactly one additional request.");
  await loadLimit.selectOption("100");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 10 of 10 loaded runs (latest 100).");
  if (requests !== 4) throw new Error("Selecting 100 runs did not issue exactly one additional request.");
  await loadLimit.selectOption("30");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 10 of 10 loaded runs (latest 30).");
  if (requests !== 5) throw new Error("Restoring 30 runs did not issue exactly one additional request.");
  const repeatedRunLabel = page.locator("#agent-runs").getByText("researcher · knowledge.search", { exact: true });
  await repeatedRunLabel.first().waitFor();
  if (await repeatedRunLabel.count() !== 5) {
    const rendered = await page.locator("#agent-runs .item-title").allTextContents();
    throw new Error("Agent-run fixture expected five researcher knowledge.search rows; found " + await repeatedRunLabel.count() + " among: " + JSON.stringify(rendered));
  }
  const sort = page.locator("#agent-run-sort");
  await sort.selectOption("profile");
  if (await page.locator("#agent-runs .item-title").first().textContent() !== "auditor · calendar.check") throw new Error("Agent-run profile sort did not order profiles A–Z.");
  await sort.selectOption("status");
  if (await page.locator("#agent-runs .item-copy").first().textContent() !== "completed") throw new Error("Agent-run status sort did not place completed runs first.");
  await sort.selectOption("recent");
  if (await page.locator("#agent-runs .item-title").first().textContent() !== "researcher · documents.search") throw new Error("Agent-run newest-first sort did not restore chronological order.");
  const status = page.locator("#agent-run-status-filter");
  const profile = page.locator("#agent-run-profile-filter");
  const query = page.locator("#agent-run-query");
  await status.selectOption("failed");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 1 of 10 loaded runs (latest 30).");
  if (await page.locator("#agent-runs").getByText("curator · memory.propose", { exact: true }).count() !== 1) throw new Error("Status filter did not isolate failed run.");
  await status.selectOption("all");
  await profile.selectOption("researcher");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 6 of 10 loaded runs (latest 30).");
  await profile.selectOption("all");
  await query.fill("PROVIDER_TIMEOUT");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 1 of 10 loaded runs (latest 30).");
  const jsonDownloadPromise = page.waitForEvent("download");
  await page.locator("#export-agent-runs-json").click();
  const jsonDownload = await jsonDownloadPromise;
  if (jsonDownload.suggestedFilename() !== "humanity-os-agent-runs-" + new Date().toISOString().slice(0, 10) + ".json") throw new Error("Agent-run JSON export used an unexpected filename.");
  const jsonStream = await jsonDownload.createReadStream();
  const jsonChunks = [];
  for await (const chunk of jsonStream) jsonChunks.push(chunk);
  const exportedRuns = JSON.parse(Buffer.concat(jsonChunks).toString("utf8"));
  if (exportedRuns.length !== 1 || exportedRuns[0].id !== "run-filter-102") throw new Error("Agent-run JSON export did not apply the active metadata filters.");
  const expectedKeys = ["id", "agent_id", "tool_name", "status", "started_at", "error_code"];
  if (JSON.stringify(Object.keys(exportedRuns[0])) !== JSON.stringify(expectedKeys)) throw new Error("Agent-run JSON export included unexpected fields or changed the metadata allowlist.");
  const exportedText = JSON.stringify(exportedRuns);
  for (const secret of ["PRIVATE_ARGUMENT_SENTINEL", "PRIVATE_RESULT_SENTINEL", "PRIVATE_TRACE_SENTINEL", "PRIVATE_SESSION_SENTINEL"]) {
    if (exportedText.includes(secret)) throw new Error("Agent-run JSON export leaked private runtime payload metadata: " + secret);
  }
  await page.locator("#agent-run-clear-filters").click();
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 10 of 10 loaded runs (latest 30)." && document.querySelector("#agent-run-query")?.value === "" && document.querySelector("#agent-run-status-filter")?.value === "all" && document.querySelector("#agent-run-profile-filter")?.value === "all" && document.querySelector("#agent-run-sort")?.value === "recent");
  if (await page.locator("#agent-run-clear-filters").isEnabled()) throw new Error("Clear filters stayed enabled after reset.");
  await page.locator("#agent-run-date-from").fill("2026-12-29");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 4 of 10 loaded runs (latest 30).");
  const dateJsonDownloadPromise = page.waitForEvent("download");
  await page.locator("#export-agent-runs-json").click();
  const dateJsonDownload = await dateJsonDownloadPromise;
  const dateJsonStream = await dateJsonDownload.createReadStream();
  const dateJsonChunks = [];
  for await (const chunk of dateJsonStream) dateJsonChunks.push(chunk);
  const dateExportedRuns = JSON.parse(Buffer.concat(dateJsonChunks).toString("utf8"));
  const dateExportedIds = dateExportedRuns.map(run => run.id).sort();
  if (JSON.stringify(dateExportedIds) !== JSON.stringify(["run-filter-101", "run-filter-102", "run-filter-103", "run-filter-107"])) {
    throw new Error("Date-filtered JSON export did not contain exactly the inclusive From-date records.");
  }
  await page.locator("#agent-run-date-from").fill("");
  await page.locator("#agent-run-date-to").fill("2026-11-30");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 1 of 10 loaded runs (latest 30).");
  if (await page.locator("#agent-runs").getByText("auditor · calendar.check", { exact: true }).count() !== 1) throw new Error("Inclusive Through date did not retain the November 30 boundary record.");
  const dateCsvDownloadPromise = page.waitForEvent("download");
  await page.locator("#export-agent-runs").click();
  const dateCsvDownload = await dateCsvDownloadPromise;
  const dateCsvStream = await dateCsvDownload.createReadStream();
  const dateCsvChunks = [];
  for await (const chunk of dateCsvStream) dateCsvChunks.push(chunk);
  const dateCsvText = Buffer.concat(dateCsvChunks).toString("utf8").replace(/^\uFEFF/, "");
  const dateCsvLines = dateCsvText.trim().split(/\r?\n/);
  if (dateCsvLines.length !== 2 || !dateCsvLines[1].startsWith('"run-filter-109",')) {
    throw new Error("Date-filtered CSV export did not contain exactly the inclusive Through-date record.");
  }
  await page.locator("#agent-run-date-from").fill("2026-11-30");
  await page.locator("#agent-run-date-to").fill("2026-12-01");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 2 of 10 loaded runs (latest 30).");
  const rolloverJsonPromise = page.waitForEvent("download");
  await page.locator("#export-agent-runs-json").click();
  const rolloverJsonDownload = await rolloverJsonPromise;
  const rolloverJsonStream = await rolloverJsonDownload.createReadStream();
  const rolloverJsonChunks = [];
  for await (const chunk of rolloverJsonStream) rolloverJsonChunks.push(chunk);
  const rolloverIds = JSON.parse(Buffer.concat(rolloverJsonChunks).toString("utf8")).map(run => run.id).sort();
  if (JSON.stringify(rolloverIds) !== JSON.stringify(["run-filter-109", "run-filter-110"])) {
    throw new Error("Calendar rollover date was not rejected from the inclusive date range.");
  }
  await page.locator("#agent-run-date-from").fill("2026-12-28");
  await page.locator("#agent-run-date-to").fill("2026-12-29");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 5 of 10 loaded runs (latest 30).");
  await page.locator("#agent-run-date-from").fill("2026-12-29");
  await page.locator("#agent-run-date-to").fill("2026-12-28");
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 0 of 10 loaded runs (latest 30).");
  if (await page.locator("#agent-runs").getByText("From date must be on or before Through date.", { exact: true }).count() !== 1) throw new Error("Inverted date range did not explain how to correct the bounds.");
  if (!await page.locator("#export-agent-runs-json").isDisabled()) throw new Error("JSON export remained enabled for an empty date-filter result.");
  await page.locator("#agent-run-clear-filters").click();
  await page.waitForFunction(() => document.querySelector("#agent-run-count")?.textContent === "Showing 10 of 10 loaded runs (latest 30)." && document.querySelector("#agent-run-date-from")?.value === "" && document.querySelector("#agent-run-date-to")?.value === "");
  if (requests !== 5 || JSON.stringify(requestedLimits) !== JSON.stringify(["30", "50", "50", "100", "30"])) throw new Error("Agent-run load-size changes or failed-request recovery did not preserve the expected bounded request sequence.");
  await page.unroute("**/v1/agents/runs**");
  console.log("Browser agent-run regression passed: search/status/profile/date filters, bounded CSV/JSON export, metadata allowlist, private-payload exclusion, and no extra API requests.");
}

try {
  await page.goto(baseURL, { waitUntil: "networkidle" });
  await verifyThemeModes();
  await verifyPasswordVisibilityControls();
  await page.addScriptTag({ content: axeSource });
  await audit("login");
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await page.waitForFunction(() => document.querySelector("#status-message")?.textContent === "Workspace unlocked.");
  await audit("overview");
  await verifyWorkspaceTabArrowNavigation();
  await verifyNotesSearchShortcut();
  await verifyDocumentsSearchShortcut();
  await verifyNotesSearchClear();
  await verifyNotesSearchRace();
  await verifyNotesLocalSorting();
  await verifyNotesHistoryRace();
  await verifyNotesHistoryFilter();
  await verifyDocumentLibraryFilters();
  await verifyDocumentSearchWorkspaceInvalidation();
  await verifyDocumentAnswerInvalidation();
  await verifyGroundedAnswerClipboard();
  await verifyDocumentSourceWorkspaceInvalidation();
  await verifyAgentRunFilters();
  await verifyRememberedWorkspaceTab();
  await audit("overview");
  await audit("notes");
  await verifyNoteClipboard();

  for (const [tab, label] of [
    ["notes", "notes"],
    ["documents", "documents"],
    ["memory", "memory-review"],
    ["agents", "agents"],
    ["security", "security"],
    ["members", "people-access"]
  ]) {
    await page.locator(`[data-tab="${tab}"]`).click();
    await page.locator(`#tab-${tab}`).waitFor({ state: "visible" });
    await audit(label);
    if (tab === "documents") { await verifySourceClipboard(); await verifyBinaryDocumentUpload(); await verifyOriginalSourceDownload(); await verifyExtractedTextDownload(); }
    if (tab === "notes") await verifyNotesBulkExport();
    if (tab === "security") {
      await verifyPasswordVisibility("current-password");
      await verifyPasswordVisibility("new-password");
      await verifyPasswordVisibility("confirm-new-password");
      await verifyWorkspaceExportDownload();
    }
  }

  await verifyOriginalSourceDownloadSignOut();

  await page.keyboard.press("Tab");
  const focusVisible = await page.evaluate(() => {
    const element = document.activeElement;
    if (!element || element === document.body) return false;
    const style = getComputedStyle(element);
    return style.outlineStyle !== "none" || style.boxShadow !== "none";
  });
  if (!focusVisible) failures.push({ screen: "keyboard", id: "visible-focus", impact: "serious", nodes: [] });

  if (failures.length) {
    console.error(`Accessibility audit failed with ${failures.length} violation(s).`);
    process.exitCode = 1;
  } else {
    console.log("axe-core WCAG 2.2 A/AA scan passed for login and all primary workspace tabs.");
  }
} finally {
  await browser.close();
}
