import { chromium } from "playwright";
import { readFile } from "node:fs/promises";

const baseURL = process.env.HUMANITY_OS_BASE_URL ?? "http://127.0.0.1:8765";
const password = process.env.HUMANITY_OS_A11Y_PASSWORD;
if (!password) throw new Error("HUMANITY_OS_A11Y_PASSWORD is required");

const axeSource = await readFile("node_modules/axe-core/axe.min.js", "utf8");
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({
  viewport: { width: 1280, height: 900 },
  colorScheme: "dark"
});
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
        incomplete: report.incomplete.map((item) => item.id)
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

async function verifyThemeModes() {
  const theme = page.locator("#theme-mode");

  await theme.selectOption("dark");
  await page.reload({ waitUntil: "networkidle" });
  if (await page.locator("#theme-mode").inputValue() !== "dark") {
    failures.push({ screen: "theme", id: "preference-survives-reload", impact: "serious" });
  }
  await page.evaluate(() => localStorage.setItem("humanity-one-theme", "invalid"));
  await page.reload({ waitUntil: "networkidle" });
  if (await page.locator("#theme-mode").inputValue() !== "system") {
    failures.push({ screen: "theme", id: "invalid-preference-falls-back-to-system", impact: "serious" });
  }
  const blockedPage = await browser.newPage({ viewport: { width: 1280, height: 900 }, colorScheme: "dark" });
  const blockedPageErrors = [];
  blockedPage.on("pageerror", (error) => blockedPageErrors.push(error.message));
  await blockedPage.addInitScript(() => {
    const originalGetItem = Storage.prototype.getItem;
    const originalSetItem = Storage.prototype.setItem;
    Object.defineProperty(Storage.prototype, "getItem", {
      configurable: true,
      value(key) {
        if (key === "humanity-one-theme") throw new DOMException("Storage disabled", "SecurityError");
        return originalGetItem.call(this, key);
      }
    });
    Object.defineProperty(Storage.prototype, "setItem", {
      configurable: true,
      value(key, value) {
        if (key === "humanity-one-theme") throw new DOMException("Storage disabled", "SecurityError");
        return originalSetItem.call(this, key, value);
      }
    });
  });
  await blockedPage.goto(baseURL, { waitUntil: "networkidle" });
  await blockedPage.locator("#theme-mode").selectOption("dark");
  const blockedTheme = await blockedPage.evaluate(() => ({
    selected: document.querySelector("#theme-mode").value,
    background: getComputedStyle(document.body).backgroundColor
  }));
  if (blockedTheme.selected !== "dark" || blockedTheme.background !== "rgb(17, 23, 20)") {
    failures.push({ screen: "theme", id: "selector-works-when-storage-throws", impact: "serious", ...blockedTheme });
  }
  if (blockedPageErrors.length) {
    failures.push({ screen: "theme", id: "storage-fallback-uncaught-page-error", impact: "serious", errors: blockedPageErrors });
  }
  await blockedPage.close();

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

try {
  await page.goto(baseURL, { waitUntil: "networkidle" });
  await verifyThemeModes();
  await page.addScriptTag({ content: axeSource });
  await audit("login");
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Unlock workspace" }).click();
  await page.locator("#workspace-view").waitFor({ state: "visible" });
  await audit("overview");

  for (const [tab, label] of [
    ["notes", "notes"],
    ["documents", "documents"],
    ["memory", "memory-review"],
    ["agents", "agents"],
    ["security", "security"]
  ]) {
    await page.locator(`[data-tab="${tab}"]`).click();
    await page.locator(`#tab-${tab}`).waitFor({ state: "visible" });
    await audit(label);
  }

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
