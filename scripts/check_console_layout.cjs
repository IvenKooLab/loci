// Optional browser smoke test. Run against a local offline demo with Playwright installed.
// node scripts/check_console_layout.cjs http://127.0.0.1:18897/ui
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function check() {
  const url = new URL(process.argv[2]);
  assert.equal(url.hostname, "127.0.0.1");
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    const page = await browser.newPage({ locale: "zh-CN" });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(url.href);
    await page.waitForSelector(".ws-action");
    const tabs = await page.locator("nav [data-tab]").evaluateAll(nodes => nodes.map(n => n.dataset.tab));
    assert.equal(tabs.length, 9);
    for (const width of [1180, 860, 390]) {
      await page.setViewportSize({ width, height: 780 });
      for (const theme of ["light", "dark"]) {
        if (await page.getAttribute("html", "data-theme") !== theme) await page.click("#theme-btn");
        for (const tab of tabs) {
          await page.click("[data-tab=" + tab + "]");
          await page.waitForSelector("#tab-" + tab);
          if (tab === "dash") {
            await page.click("[data-mode=ask]");
            await page.keyboard.press("Control+k");
            assert.equal(await page.evaluate(() => document.activeElement.id), "q");
            await page.fill("#q", process.env.TEST_QUERY || "loci");
            await Promise.all([
              page.waitForResponse(r => new URL(r.url()).pathname === "/search"),
              page.click("#qbtn"),
            ]);
          }
          await page.waitForLoadState("networkidle");
          const overflow = await page.locator("main").evaluate(m => m.scrollWidth - m.clientWidth);
          assert.ok(overflow <= 1, [width, theme, tab, overflow].join(" "));
        }
      }
    }
    assert.deepEqual(errors, []);
    console.log("Console layout passed at three widths in both themes.");
  } finally {
    await browser.close();
  }
}
check().catch(error => { console.error(error); process.exitCode = 1; });
