/**
 * DATA INSIGHT AI — evidence capture.
 * Drives a real browser against the running server and saves screenshots to
 * docs/screenshots/. Also asserts that the key UI elements actually render.
 *
 *   node tests/screenshots.js            (server must run on :8000)
 */
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = process.env.BASE_URL || "http://localhost:8000";
const OUT = path.join(__dirname, "..", "docs", "screenshots");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* The chat and the report modal scroll internally; un-clip them so a full-page
   screenshot shows the whole analysis instead of only the last screen. */
async function unclip(page) {
  await page.addStyleTag({ content: `
    .chat-scroll { max-height: none !important; overflow: visible !important; }
    .modal { max-height: none !important; overflow: visible !important; }
    .modal-backdrop { position: static !important; display: block !important;
      background: transparent !important; padding: 0 !important; backdrop-filter: none !important; }
  ` });
}

async function shot(page, name, opts = {}) {
  const file = path.join(OUT, name + ".png");
  await page.screenshot({ path: file, fullPage: !!opts.fullPage });
  const kb = (fs.statSync(file).size / 1024).toFixed(0);
  console.log(`  ✓ ${name}.png (${kb} KB)`);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const results = [];

  // ---------------------------------------------------------------- desktop
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 950 }, deviceScaleFactor: 1.5 });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));

  console.log("Arabic / RTL");
  await page.goto(BASE + "/#/dashboard", { waitUntil: "networkidle" });
  await page.waitForSelector(".kpi-value", { timeout: 15000 });
  await sleep(900);
  await shot(page, "01-dashboard-ar", { fullPage: true });
  const kpiText = await page.locator(".kpi-value").first().innerText();
  results.push(["dashboard KPI rendered", kpiText.includes("424,992") || kpiText.length > 3, kpiText]);

  const chartCount = await page.locator(".chart-box svg").count();
  results.push(["dashboard charts rendered", chartCount >= 3, `${chartCount} svgs`]);

  // ------------------------------------------------------------- the analyst
  await page.click('.nav-item[data-page="analyst"]');
  await page.waitForSelector("#questionInput");
  await sleep(500);
  await shot(page, "02-analyst-empty-ar");

  await page.fill("#questionInput", "لماذا انخفضت المبيعات هذا الشهر مقارنة بالشهر الماضي؟");
  await page.click("#sendBtn");
  await page.waitForSelector(".pipeline", { timeout: 8000 });
  await sleep(700);
  await shot(page, "03-analyst-thinking-ar");
  await page.waitForSelector(".result", { timeout: 40000 });
  await sleep(1400);
  await unclip(page);
  await sleep(500);
  await shot(page, "04-analyst-result-ar", { fullPage: true });

  const shortAnswer = await page.locator(".short-answer div").last().innerText();
  results.push(["analyst returns DB-backed answer", /ر\.س|SAR/.test(shortAnswer), shortAnswer.slice(0, 90)]);

  // transparency panel (the executed SQL)
  await page.locator("details.disclose summary").first().click();
  await sleep(600);
  const sqlVisible = await page.locator("pre.sql").first().isVisible();
  const sqlText = await page.locator("pre.sql").first().innerText();
  results.push(["SQL transparency panel", sqlVisible && /select/i.test(sqlText), sqlText.slice(0, 80)]);
  await page.locator("details.disclose summary").first().scrollIntoViewIfNeeded();
  await page.waitForTimeout(400);
  await shot(page, "05-analyst-sql-transparency-ar");

  // ---------------------------------------------------------------- reports
  await page.click('.nav-item[data-page="reports"]');
  await page.waitForSelector(".report-card", { timeout: 15000 });
  await sleep(700);
  await shot(page, "06-reports-ar", { fullPage: true });
  const reportCount = await page.locator(".report-card").count();
  results.push(["reports list", reportCount > 0, `${reportCount} reports`]);

  await page.locator(".report-card").first().click();
  await page.waitForSelector(".modal .result", { timeout: 20000 });
  await sleep(1200);
  await unclip(page);
  await sleep(400);
  await shot(page, "07-report-modal", { fullPage: true });
  await page.keyboard.press("Escape");

  // ------------------------------------------------------------------- data
  await page.click('.nav-item[data-page="data"]');
  await page.waitForSelector(".table-card", { timeout: 15000 });
  await sleep(600);
  await shot(page, "08-data-ar", { fullPage: true });
  const salesRows = await page.locator(".table-card").first().innerText();
  results.push(["data catalogue", /sales/.test(salesRows), salesRows.replace(/\n/g, " ").slice(0, 80)]);

  // -------------------------------------------------------------- English UI
  console.log("English / LTR");
  await page.click("#langToggle");
  await page.waitForTimeout(600);
  await page.click('.nav-item[data-page="dashboard"]');
  await page.waitForSelector(".kpi-value", { timeout: 15000 });
  await page.waitForTimeout(1000);
  await shot(page, "09-dashboard-en", { fullPage: true });
  const enDir = await page.evaluate(() => document.documentElement.dir);
  results.push(["LTR direction applied", enDir === "ltr", `dir=${enDir}`]);

  await page.click('.nav-item[data-page="analyst"]');
  await page.waitForSelector("#questionInput");
  await page.fill("#questionInput", "Why did sales drop this month compared to last month?");
  await page.click("#sendBtn");
  await page.waitForSelector(".result", { timeout: 40000 });
  await sleep(1300);
  await unclip(page);
  await sleep(400);
  await shot(page, "10-analyst-result-en", { fullPage: true });
  const en = await page.locator(".short-answer div").last().innerText();
  results.push(["English question", /Revenue|SAR/.test(en), en.slice(0, 80)]);

  // ------------------------------------------------------------------ mobile
  console.log("Mobile");
  const mctx = await browser.newContext({ viewport: { width: 414, height: 900 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  const mpage = await mctx.newPage();
  await mpage.goto(BASE + "/#/dashboard", { waitUntil: "networkidle" });
  await mpage.waitForSelector(".kpi-value", { timeout: 15000 });
  await sleep(900);
  await shot(mpage, "11-mobile-dashboard-ar", { fullPage: true });
  await mpage.click("#menuBtn");
  await sleep(500);
  await shot(mpage, "12-mobile-menu-ar");

  await browser.close();

  // ------------------------------------------------------------------ report
  console.log("\nAssertions");
  let failed = 0;
  for (const [name, ok, detail] of results) {
    console.log(`  ${ok ? "PASS" : "FAIL"}  ${name} — ${detail}`);
    if (!ok) failed++;
  }
  if (errors.length) {
    console.log("\nConsole errors:");
    errors.slice(0, 10).forEach((e) => console.log("  ! " + e));
  } else {
    console.log("\nNo console errors.");
  }
  fs.writeFileSync(path.join(OUT, "capture-log.json"),
    JSON.stringify({ results, consoleErrors: errors, capturedAt: new Date().toISOString() }, null, 2));
  process.exit(failed > 0 || errors.length > 0 ? 1 : 0);
})();
