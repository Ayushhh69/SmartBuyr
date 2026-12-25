// node --test extension/tests/detect.test.cjs
const test = require("node:test");
const assert = require("node:assert");
const { sbDetect } = require("../stores.js");

test("Amazon.in product addresses give a clean /dp/ address", () => {
  const want = { store: "amazon", id: "B0CX23V2ZK", url: "https://www.amazon.in/dp/B0CX23V2ZK" };
  for (const href of [
    "https://www.amazon.in/dp/B0CX23V2ZK",
    "https://www.amazon.in/Some-Product-Name/dp/B0CX23V2ZK/ref=sr_1_3?crid=ABC&keywords=x",
    "https://www.amazon.in/gp/product/b0cx23v2zk?th=1",
    "https://amazon.in/gp/aw/d/B0CX23V2ZK/",
  ]) assert.deepStrictEqual(sbDetect(href), want, href);
});

test("Flipkart product addresses keep the item path and the pid only", () => {
  assert.deepStrictEqual(
    sbDetect("https://www.flipkart.com/some-phone-128-gb/p/itm6ac6485515ae4?pid=MOBGTAGPTB3VS24W&lid=LSTMOB&marketplace=FLIPKART&q=phone"),
    { store: "flipkart", id: "MOBGTAGPTB3VS24W", url: "https://www.flipkart.com/some-phone-128-gb/p/itm6ac6485515ae4?pid=MOBGTAGPTB3VS24W" });
});

test("pages that are not a product page give nothing", () => {
  for (const href of [
    "https://www.amazon.in/", "https://www.amazon.in/s?k=headphones", "https://www.amazon.in/dp/SHORT",
    "https://www.flipkart.com/search?q=phone", "https://www.flipkart.com/some-phone/p/itm6ac6485515ae4",
    "https://www.flipkart.com/some-phone/p/itm6ac6485515ae4?pid=short",
    "https://www.amazon.com/dp/B0CX23V2ZK", "https://amazon.in.evil.example/dp/B0CX23V2ZK",
    "https://evil.example/?u=https://www.amazon.in/dp/B0CX23V2ZK", "not a url", "",
  ]) assert.strictEqual(sbDetect(href), null, href);
});

test("nothing personal survives: tracking parameters and referral tags are dropped", () => {
  const got = sbDetect("https://www.amazon.in/x/dp/B0CX23V2ZK?tag=someone-21&ref_=abc&psc=1");
  assert.ok(!/tag=|ref|psc/.test(got.url));
});
