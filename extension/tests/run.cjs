// Loads the extension in headless Chrome and drives its panel, popup and options
// page against a LOCAL page that imitates the stores' product addresses.
//
//   node extension/tests/run.cjs
//
// Needs: a SmartBuyr backend in test mode (APP_ENV=test SMARTBUYR_FIXTURE_PROVIDER=1)
// at SMARTBUYR_API (default http://localhost:5315), puppeteer-core (set PPTR to a
// folder holding node_modules/puppeteer-core, or install it), and Chrome.
//
// The test works on a temporary COPY of the extension in which localhost is added as
// a stand-in for the two stores. The shipped manifest and stores.js never name
// localhost as a store. No request is made to Amazon or Flipkart: Chrome is started
// with every host except localhost unresolvable.
const fs = require("fs"), os = require("os"), path = require("path"), http = require("http");
const puppeteer = require(process.env.PPTR ? path.join(process.env.PPTR, "node_modules", "puppeteer-core") : "puppeteer-core");

const API = process.env.SMARTBUYR_API || "http://localhost:5315";
const PORT = Number(process.env.FIXTURE_PORT || 5335);
const CHROME = process.env.CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const SHOTS = process.env.SHOT_DIR || "";
const src = path.join(__dirname, "..");
const results = [];
const ok = (name, cond, detail = "") => { results.push(!!cond); console.log(`${cond ? "PASS" : "FAIL"}  ${name}${detail ? "  (" + detail + ")" : ""}`); };
const post = (p, body) => fetch(API + p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(r => r.json());

function testCopy() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "smartbuyr-ext-"));
  for (const f of fs.readdirSync(src)) if (fs.statSync(path.join(src, f)).isFile()) fs.copyFileSync(path.join(src, f), path.join(dir, f));
  const manifest = JSON.parse(fs.readFileSync(path.join(dir, "manifest.json"), "utf8"));
  manifest.content_scripts[0].matches.push("http://localhost/*", "http://127.0.0.1/*");
  manifest.host_permissions = ["http://localhost/*", "http://127.0.0.1/*"];   // stands in for the grant the options page asks for
  fs.writeFileSync(path.join(dir, "manifest.json"), JSON.stringify(manifest, null, 2));
  fs.appendFileSync(path.join(dir, "stores.js"), `\nSB_HOSTS["localhost:${PORT}"] = "amazon"; SB_HOSTS["127.0.0.1:${PORT}"] = "flipkart";\n`);
  return dir;
}

const panel = (page, sel) => page.evaluate(sel => {
  const host = document.getElementById("smartbuyr-panel");
  const el = host && host.shadowRoot.querySelector(sel);
  return el ? el.textContent : null;
}, sel);
const waitPanel = (page, sel) => page.waitForFunction(sel => {
  const host = document.getElementById("smartbuyr-panel");
  return !!(host && host.shadowRoot.querySelector(sel));
}, { timeout: 8000 }, sel);

(async () => {
  const R = Date.now().toString(36).toUpperCase().slice(-6);
  const TRACKED = `B0E${R}1`, FRESH = `B0E${R}2`, FK = `ACCEXTN${R}001`;
  await post("/api/test/fixture/product", { store: "amazon", store_id: TRACKED, title: "Extension Test Speaker (fixture)", price: 4000, url: `https://www.amazon.in/dp/${TRACKED}` });
  await post("/api/test/fixture/product", { store: "amazon", store_id: FRESH, title: "Extension Test Cable (fixture)", price: 250, url: `https://www.amazon.in/dp/${FRESH}` });
  await post("/api/test/fixture/product", { store: "flipkart", store_id: FK, title: "Extension Test Bottle (fixture)", price: 600, url: `https://www.flipkart.com/ext-bottle/p/itmext1?pid=${FK}` });
  await post("/api/test/fixture/replay", { store: "amazon", store_id: TRACKED, points: [[20, 4800], [14, 4500], [7, 4600], [1, 4000]] });
  await post("/api/test/fixture/replay", { store: "flipkart", store_id: FK, points: [[5, 700], [1, 600]] });

  const server = http.createServer((req, res) => {
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    res.end(`<!doctype html><html lang="en"><title>Fixture store page</title><body><h1>Fixture product page</h1><p>${req.url.replace(/[<&]/g, "")}</p><span id="price">₹9,99,999</span></body></html>`);
  }).listen(PORT, "127.0.0.1");
  const dir = testCopy();
  const browser = await puppeteer.launch({
    executablePath: CHROME, headless: true, pipe: true, enableExtensions: [dir],
    args: ["--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE localhost , EXCLUDE 127.0.0.1"],
    defaultViewport: { width: 1280, height: 800 },
  });
  let code = 2;
  try {
    const swTarget = await browser.waitForTarget(t => t.type() === "service_worker" && t.url().endsWith("background.js"), { timeout: 15000 });
    const extId = new URL(swTarget.url()).host;
    const sw = await swTarget.worker();
    const setBase = base => sw.evaluate(base => chrome.storage.sync.set({ apiBase: base, appBase: base ? "http://localhost:5305" : "" }), base);
    ok("extension loaded with a service worker", !!extId);
    const granted = await sw.evaluate(() => chrome.runtime.getManifest().permissions.join(","));
    ok("declared permissions are only storage and activeTab", granted === "storage,activeTab", granted);

    const page = await browser.newPage();
    const calls = [];
    // every request the fixture page itself makes (the worker's calls are checked through the API results)
    page.on("request", r => calls.push(r.url()));

    // no address set yet
    await page.goto(`http://localhost:${PORT}/Fixture-Speaker/dp/${TRACKED}/ref=sr_1_1?tag=x`, { waitUntil: "load" });
    await waitPanel(page, '[data-sb="sb-setup"]');
    ok("panel: asks for the SmartBuyr address when none is set", true);

    // unreachable address: a plain error with a retry
    await setBase("http://localhost:5999");
    await page.reload({ waitUntil: "load" });
    await waitPanel(page, '[data-sb="error"]');
    ok("panel: says so when SmartBuyr cannot be reached", (await panel(page, '[data-sb="error"]')).includes("could not be reached") && await panel(page, '[data-sb="sb-retry"]') === "Try again");

    // tracked product: price, range, line, link
    await setBase(API);
    await page.evaluate(() => document.getElementById("smartbuyr-panel").shadowRoot.querySelector('[data-sb="sb-retry"]').click());
    await waitPanel(page, '[data-sb="price"]');
    ok("panel: tracked product shows the recorded price", await panel(page, '[data-sb="price"]') === "₹4,000");
    ok("panel: shows the recorded range", (await panel(page, '[data-sb="range"]')).includes("Lowest ₹4,000, highest ₹4,800"), await panel(page, '[data-sb="range"]'));
    ok("panel: draws the history line", await page.evaluate(() => !!document.getElementById("smartbuyr-panel").shadowRoot.querySelector("svg.sb-spark path")));
    const open = await page.evaluate(() => document.getElementById("smartbuyr-panel").shadowRoot.querySelector('[data-sb="open"]').href);
    ok("panel: links to the product in SmartBuyr", /^http:\/\/localhost:5305\/\?view=product&pid=[0-9a-f]{24}$/.test(open), open);
    ok("panel: the store page's own content is untouched", await page.$eval("#price", e => e.textContent) === "₹9,99,999");
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "ext-panel-tracked.png") });

    // untracked product: Track this
    await page.goto(`http://localhost:${PORT}/Fixture-Cable/dp/${FRESH}`, { waitUntil: "load" });
    await waitPanel(page, '[data-sb="untracked"]');
    ok("panel: untracked product offers Track this", await panel(page, '[data-sb="sb-track"]') === "Track this");
    await page.evaluate(() => document.getElementById("smartbuyr-panel").shadowRoot.querySelector('[data-sb="sb-track"]').click());
    await waitPanel(page, '[data-sb="tracking"]');
    ok("panel: Track this starts tracking and shows the price", await panel(page, '[data-sb="price"]') === "₹250" && (await panel(page, '[data-sb="thin"]')).includes("Not enough history yet"));
    const looked = await fetch(`${API}/api/track/lookup?url=${encodeURIComponent("https://www.amazon.in/dp/" + FRESH)}`).then(r => r.json());
    ok("the server now tracks that product", looked.tracked === true && looked.product.current_price === 250);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "ext-panel-just-tracked.png") });

    // Flipkart address pattern
    await page.goto(`http://127.0.0.1:${PORT}/ext-bottle/p/itmext1?pid=${FK}&lid=LSTX&marketplace=FLIPKART`, { waitUntil: "load" });
    await waitPanel(page, '[data-sb="price"]');
    ok("panel: Flipkart address pattern resolves", await panel(page, '[data-sb="price"]') === "₹600");

    // not a product page: no panel; closing hides it
    await page.goto(`http://localhost:${PORT}/s?k=headphones`, { waitUntil: "load" });
    await new Promise(r => setTimeout(r, 800));
    ok("no panel on a page that is not a product", await page.$("#smartbuyr-panel") === null);
    await page.goto(`http://localhost:${PORT}/x/dp/${TRACKED}`, { waitUntil: "load" });
    await waitPanel(page, '[data-sb="price"]');
    await page.evaluate(() => document.getElementById("smartbuyr-panel").shadowRoot.querySelector('[data-sb="close"]').click());
    ok("panel: the close button removes it", await page.$("#smartbuyr-panel") === null);
    ok("the page itself made no request other than its own document", calls.every(u => u.startsWith(`http://localhost:${PORT}/`) || u.startsWith(`http://127.0.0.1:${PORT}/`)), `${calls.length} requests`);

    // popup
    const popup = await browser.newPage();
    await popup.setViewport({ width: 340, height: 420 });
    await popup.goto(`chrome-extension://${extId}/popup.html?url=${encodeURIComponent(`https://www.amazon.in/Name/dp/${TRACKED}?tag=x`)}`, { waitUntil: "load" });
    await popup.waitForSelector('[data-sb="price"]');
    ok("popup: shows the tracked price and range", await popup.$eval('[data-sb="price"]', e => e.textContent) === "₹4,000" && (await popup.$eval('[data-sb="range"]', e => e.textContent)).includes("highest ₹4,800"));
    if (SHOTS) await popup.screenshot({ path: path.join(SHOTS, "ext-popup.png") });
    await popup.goto(`chrome-extension://${extId}/popup.html?url=${encodeURIComponent("https://www.amazon.in/s?k=phones")}`, { waitUntil: "load" });
    await popup.waitForSelector(".sb-line");
    ok("popup: explains itself away from a product page", (await popup.$eval(".sb-line", e => e.textContent)).includes("Open a product page"));
    const remote = await popup.evaluate(() => [...document.querySelectorAll("script[src], link[href]")].map(e => e.src || e.href).filter(u => !u.startsWith("chrome-extension://")));
    ok("popup: loads no code from the network", remote.length === 0);

    // options
    await popup.goto(`chrome-extension://${extId}/options.html`, { waitUntil: "load" });
    await popup.waitForFunction(api => document.getElementById("apiBase").value === api, {}, API);
    ok("options: shows the saved address", true);
    await popup.$eval("#apiBase", e => { e.value = "http://insecure.example"; });
    await popup.click('button[type="submit"]');
    await popup.waitForFunction(() => document.getElementById("status").textContent.length > 0);
    ok("options: refuses a plain-http address that is not localhost", (await popup.$eval("#status", e => e.textContent)).includes("Use an https address"));

    code = results.every(Boolean) ? 0 : 1;
    console.log(`\n${results.filter(Boolean).length}/${results.length} checks passed`);
  } catch (e) {
    console.error("EXTENSION TEST CRASHED:", e);
  } finally {
    await browser.close().catch(() => {});
    server.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
  process.exit(code);
})();
