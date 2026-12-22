import { chromium } from "playwright";
import { readFile } from "node:fs/promises";

const baseURL = process.env.HUMANITY_OS_BASE_URL ?? "http://127.0.0.1:8765";
const password = process.env.HUMANITY_OS_A11Y_PASSWORD;
if (!password) throw new Error("HUMANITY_OS_A11Y_PASSWORD is required");

const axeSource = await readFile("node_modules/axe-core/axe.min.js", "utf8");
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const failures = [];

async function audit(label) {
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
  console.log(JSON.stringify({ screen: label, passes: result.passes, incomplete: result.incomplete }));
  for (const incomplete of result.incomplete) {\n    failures.push({ screen: label, id: incomplete, impact: "needs-review", nodes: [] });\n    console.error(JSON.stringify({ screen: label, incomplete }));\n  }\n  for (const violation of result.violations) {
    failures.push({ screen: label, ...violation });
    console.error(JSON.stringify({ screen: label, ...violation }));
  }
}

try {
  await page.goto(baseURL, { waitUntil: "networkidle" });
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
