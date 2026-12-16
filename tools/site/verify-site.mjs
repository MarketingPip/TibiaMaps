// Headless verification of the built site against the local server.
import puppeteer from "puppeteer-core";

const BASE = "http://127.0.0.1:8123/";
const out = { errors: [], failedRequests: [] };

const browser = await puppeteer.launch({
  executablePath: "/usr/bin/google-chrome",
  headless: "new",
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
});
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 900 });
page.on("console", (m) => { if (m.type() === "error") out.errors.push(m.text()); });
page.on("pageerror", (e) => out.errors.push("pageerror: " + e.message));
page.on("requestfailed", (r) => out.failedRequests.push(r.url() + " :: " + (r.failure()?.errorText || "")));

await page.goto(BASE, { waitUntil: "networkidle0", timeout: 60000 });
await page.waitForFunction(() => document.querySelectorAll("#grid article").length > 0, { timeout: 30000 });

out.cardsInitial = await page.$$eval("#grid article", (els) => els.length);
out.countText = await page.$eval("#count", (el) => el.textContent);
out.stats = await page.$$eval("[data-stat]", (els) => els.map((e) => e.textContent));
out.title = await page.title();
await page.screenshot({ path: "/tmp/site-grid.png" });

// Search "canary"
await page.type("#search", "canary");
await new Promise((r) => setTimeout(r, 600));
out.cardsCanary = await page.$$eval("#grid article", (els) => els.length);
out.countCanary = await page.$eval("#count", (el) => el.textContent);
out.firstTitle = await page.$eval("#grid article h2", (el) => el.textContent);

// Open the first card's modal
await page.click("#grid article [data-open]");
await page.waitForSelector("#modal:not(.hidden)", { timeout: 10000 });
await new Promise((r) => setTimeout(r, 800));
out.modalTitle = await page.$eval("#modal-title", (el) => el.textContent);
out.modalMeta = await page.$eval("#modal-meta", (el) => el.textContent);
out.modalFiles = await page.$$eval("#modal-files li", (els) => els.length);
out.modalImg = await page.$eval("#modal-img", (el) => ({ src: el.getAttribute("src") || "", shown: !el.classList.contains("hidden"), w: el.naturalWidth }));
await page.screenshot({ path: "/tmp/site-modal.png" });

// Version filter: pick 7.4
await page.keyboard.press("Escape");
await page.evaluate(() => {
  const sel = document.getElementById("version");
  sel.value = "7.4";
  sel.dispatchEvent(new Event("change"));
});
await new Promise((r) => setTimeout(r, 500));
out.cards74 = await page.$$eval("#grid article", (els) => els.length);

// Clear search, check empty state works for a nonsense query
await page.evaluate(() => {
  const s = document.getElementById("search");
  s.value = "zzzznope";
  s.dispatchEvent(new Event("input"));
});
await new Promise((r) => setTimeout(r, 600));
out.emptyShown = await page.$eval("#empty", (el) => !el.classList.contains("hidden"));

await browser.close();
console.log(JSON.stringify(out, null, 2));
