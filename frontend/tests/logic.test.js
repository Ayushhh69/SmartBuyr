import assert from "node:assert/strict";
import { test } from "node:test";
import { alertBody, alertRule, goHref, guidanceLines, mergePayload, productKey, productLinkStore, toSeries } from "../src/app/logic.js";

const PID = "507f1f77bcf86cd799439011";

test("productLinkStore recognises product links and nothing else", () => {
  assert.equal(productLinkStore("https://www.amazon.in/Some-Thing/dp/B0ABCDE123/ref=x"), "amazon");
  assert.equal(productLinkStore("amazon.in/dp/b0abcde123"), "amazon");
  assert.equal(productLinkStore("https://www.flipkart.com/tv/p/itm1?pid=TVSDD2DSPYU3BFZY&lid=1"), "flipkart");
  for (const text of ["sony headphones", "", "https://www.amazon.in/s?k=phone", "https://amazon.in.evil.example/dp/B0ABCDE123",
    "https://www.amazon.com/dp/B0ABCDE123", "https://www.flipkart.com/search?q=tv", "amazon.in/dp/B0ABCDE123 and more"]) {
    assert.equal(productLinkStore(text), "", text);
  }
});

test("productKey is stable per kind of product", () => {
  assert.equal(productKey({ _id: PID, name: "A" }), `pid:${PID}`);
  assert.equal(productKey({ _id: "3", name: "Demo" }, () => true), "cat:3");
  assert.equal(productKey({ title: "T", source: "amazon", product_url: "https://www.amazon.in/dp/X" }), "url:https://www.amazon.in/dp/X");
  assert.equal(productKey({ title: "T", source: "flipkart" }), "t:flipkart:T");
});

test("goHref always points at the redirect, never straight at a store", () => {
  assert.equal(goHref("http://api", { pid: PID, store: "amazon" }), `http://api/api/go?pid=${PID}&store=amazon`);
  assert.equal(goHref("", { pid: PID }), `/api/go?pid=${PID}`);
  assert.equal(goHref("", { url: "https://www.amazon.in/dp/X?a=1&b=2" }), "/api/go?u=https%3A%2F%2Fwww.amazon.in%2Fdp%2FX%3Fa%3D1%26b%3D2");
  assert.equal(goHref("", { pid: "1", url: "javascript:alert(1)" }), "");
  assert.equal(goHref("", {}), "");
});

test("toSeries keeps the lowest price of each day once three days are recorded", () => {
  const rows = [
    { timestamp: "2026-06-01T08:00:00", price: 120 }, { timestamp: "2026-06-01T12:00:00", price: 100 },
    { timestamp: "2026-06-02T08:00:00", price: 110 }, { timestamp: "2026-06-03T08:00:00", price: "90" },
    { timestamp: "nonsense", price: 1 }, { timestamp: "2026-06-03T09:00:00", price: "x" },
  ];
  const s = toSeries(rows);
  assert.equal(s.byDay, true);
  assert.deepEqual(s.points.map(p => p.price), [100, 110, 90]);
  const short = toSeries(rows.slice(0, 3));
  assert.equal(short.byDay, false);
  assert.deepEqual(short.points.map(p => p.price), [120, 100, 110]);
  assert.deepEqual(toSeries([]).points, []);
  assert.deepEqual(toSeries(null).points, []);
});

test("guidanceLines says nothing without enough history", () => {
  assert.deepEqual(guidanceLines(null), []);
  assert.deepEqual(guidanceLines({ enough: false, reason: "Not enough history yet" }), []);
});

test("guidanceLines states ranges, the last low and staleness", () => {
  const g = {
    enough: true, first_day: "2026-04-01", lowest_recorded: 800, is_lowest_recorded: false,
    days_since_this_low: 60, days_at_or_below: 10, stale_days: 0,
    range_30: { days: 30, low: 900, high: 1100, position: 0.25, covers_full_window: true, days_with_prices: 3 },
    range_90: { days: 90, low: 800, high: 1200, position: 0.375, covers_full_window: false, days_with_prices: 6 },
  };
  const text = guidanceLines(g).map(l => l.text);
  assert.equal(text.length, 4);
  assert.match(text[0], /Over the last 30 days it ranged from ₹900 to ₹1,100\. Today is 25% of the way/);
  assert.match(text[1], /Over the 6 days recorded in the last 90 it ranged from ₹800 to ₹1,200\. Today is 38%/);
  assert.match(text[2], /last this low 60 days ago\. The lowest recorded is ₹800/);
  assert.match(text[3], /at or below today's price for 10 days/);

  const low = guidanceLines({ ...g, is_lowest_recorded: true, days_at_or_below: 0, stale_days: 5, range_90: null,
    range_30: { days: 30, low: 700, high: 700, position: null, covers_full_window: true, days_with_prices: 5 } }).map(l => l.text);
  assert.match(low[0], /No change recorded in the last 30 days: ₹700 throughout/);
  assert.match(low[1], /lowest price SmartBuyr has recorded/);
  assert.match(low[2], /5 days old, so check the store/);
  const edge = guidanceLines({ ...g, range_90: null, range_30: { ...g.range_30, position: 0 }, days_since_this_low: 1, days_at_or_below: 0 }).map(l => l.text);
  assert.match(edge[0], /Today is the lowest\./);
  assert.match(edge[1], /1 day ago/);
});

test("alertRule and alertBody cover every alert type", () => {
  assert.equal(alertRule({ target_price: 900 }), "At or below ₹900");
  assert.equal(alertRule({ kind: "lowest_in_days", days: 30 }), "Lowest price in 30 days");
  assert.equal(alertRule({ kind: "drop_percent", percent: 10, current_price_at_creation: 1000 }), "Drops 10% from ₹1,000");
  assert.equal(alertRule({ kind: "any_drop" }), "Any price drop");
  assert.equal(alertRule({ kind: "back_in_stock" }), "Back in stock");

  assert.deepEqual(alertBody("target", { target_price: "900" }, 1000), { body: { kind: "target", target_price: 900 } });
  assert.equal(alertBody("target", { target_price: "1000" }, 1000).field, "target_price");
  assert.equal(alertBody("target", { target_price: "" }, 1000).field, "target_price");
  assert.deepEqual(alertBody("lowest_in_days", { days: "30" }, 0), { body: { kind: "lowest_in_days", days: 30 } });
  assert.equal(alertBody("lowest_in_days", { days: "3" }, 0).field, "days");
  assert.equal(alertBody("lowest_in_days", { days: "7.5" }, 0).field, "days");
  assert.deepEqual(alertBody("drop_percent", { percent: "12.5" }, 0), { body: { kind: "drop_percent", percent: 12.5 } });
  assert.equal(alertBody("drop_percent", { percent: "95" }, 0).field, "percent");
  assert.deepEqual(alertBody("any_drop", {}, 0), { body: { kind: "any_drop" } });
  assert.deepEqual(alertBody("back_in_stock", {}, 0), { body: { kind: "back_in_stock" } });
});

test("mergePayload carries everything the browser had and drops only broken entries", () => {
  const saved = [{ key: "pid:1", item: { name: "A" }, price: 10, at: "2026-06-01T00:00:00Z" }, { key: "", item: {} }, null, { key: "t:x", price: "abc" }];
  const out = mergePayload("device-1", saved, undefined);
  assert.equal(out.device_id, "device-1");
  assert.deepEqual(out.saved, [
    { key: "pid:1", item: { name: "A" }, price: 10, at: "2026-06-01T00:00:00Z" },
    { key: "t:x", item: {}, price: null, at: null },
  ]);
  assert.deepEqual(out.recent, []);
});
