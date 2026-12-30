// See docs/assets/SCREENSHOTS.md for the synthetic preview server.
const { chromium } = require("playwright");

async function capture(browser, locale) {
  const zh = locale === "zh-CN";
  const page = await browser.newPage({
    locale,
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1.5,
  });
  const origin = "http://127.0.0.1:18895";
  await page.route("**/*", route => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  const health = await (await page.request.get(origin + "/health")).json();
  if (!health.me?.preview) throw Error("Expected the synthetic demo server");
  const save = async theme => {
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      animations: "disabled",
      path: "docs/assets/console-demo-" + (zh ? "zh-" : "") + theme + ".png",
    });
  };
  await page.goto(origin + "/ui");
  await page.locator(".ws-note").first().click();
  await page.waitForSelector(".ws-body");
  await save("light");
  await page.click("#theme-btn");
  await page.click("[data-tab=dash]");
  await page.fill("#q", zh ? "Atlas 为什么改用 SHT45 湿度传感器？" :
    "Why did Atlas switch from BME280 to SHT45?");
  await page.click("#qbtn");
  await page.waitForSelector("#ev-body");
  await page.waitForSelector("#ev-backlinks");
  await save("dark");
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    for (const locale of ["en-US", "zh-CN"]) await capture(browser, locale);
  } finally {
    await browser.close();
  }
})();
