// Pure logic, with no React and no browser globals, so it can be tested with `node --test`.

export const isObjectId = s => typeof s === "string" && /^[a-f0-9]{24}$/i.test(s);
export const isWebUrl = u => typeof u === "string" && /^https?:\/\//i.test(u);
export const titleOf = p => p.name || p.title || "Unknown Product";
export const priceOf = p => p.current_price || p.price || 0;
export const storeName = s => (s === "amazon" ? "Amazon" : s === "flipkart" ? "Flipkart" : "");
export const fmt = n => (n ? "₹" + Number(n).toLocaleString("en-IN") : "—");
export const pct = (a, b) => (b ? (((a - b) / b) * 100).toFixed(1) : 0);

// The API sends naive UTC datetimes
export const parseUTC = s => new Date(typeof s === "string" && !/(Z|[+-]\d\d:?\d\d)$/.test(s) ? `${s}Z` : s);

// Does the text look like a product link the tracker can read? Mirrors backend/links.py loosely;
// the server makes the real decision.
export function productLinkStore(text) {
  const t = (text || "").trim();
  if (!t || /\s/.test(t)) return "";
  const m = t.match(/^(?:https?:\/\/)?([a-z0-9.-]+)(\/[^\s]*)?$/i);
  if (!m) return "";
  const host = m[1].toLowerCase();
  const path = m[2] || "";
  if ((host === "amazon.in" || host.endsWith(".amazon.in")) && /\/(?:dp|gp\/product|gp\/aw\/d)\/[a-z0-9]{10}/i.test(path)) return "amazon";
  if ((host === "flipkart.com" || host.endsWith(".flipkart.com")) && /[?&]pid=[a-z0-9]{16}/i.test(path)) return "flipkart";
  return "";
}

// A stable key for a product wherever it came from: a tracked record, a demo product or a search result.
export function productKey(p, isDemo = () => false) {
  if (isDemo(p)) return `cat:${p._id}`;
  if (isObjectId(p._id)) return `pid:${p._id}`;
  return p.product_url ? `url:${p.product_url}` : `t:${p.source || ""}:${titleOf(p)}`;
}

// The address of the outbound redirect. A tracked product goes by its record; a search result by its own link.
export function goHref(base, { pid, store, url }) {
  if (isObjectId(pid)) return `${base}/api/go?pid=${pid}${store ? `&store=${encodeURIComponent(store)}` : ""}`;
  return isWebUrl(url) ? `${base}/api/go?u=${encodeURIComponent(url)}` : "";
}

// Rows from /api/price-history become one series: the lowest price per day,
// or per check when the record spans fewer than three days.
export function toSeries(rows, locale = "en-IN") {
  const pts = (rows || [])
    .map(r => ({ t: parseUTC(r.timestamp).getTime(), price: Number(r.price) }))
    .filter(p => Number.isFinite(p.t) && Number.isFinite(p.price))
    .sort((a, b) => a.t - b.t);
  const dayKey = t => new Date(t).toDateString();
  const byDay = new Set(pts.map(p => dayKey(p.t))).size >= 3;
  const out = [];
  for (const p of pts) {
    const k = byDay ? dayKey(p.t) : Math.floor(p.t / 60000);
    const last = out[out.length - 1];
    if (last && last.k === k) last.price = Math.min(last.price, p.price);
    else out.push({ k, t: p.t, price: p.price });
  }
  const label = t => {
    const d = new Date(t);
    const day = d.toLocaleDateString(locale, { day: "2-digit", month: "short" });
    return byDay ? day : `${day}, ${d.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })}`;
  };
  return { byDay, points: out.map(p => ({ date: label(p.t), price: p.price })) };
}

const days = n => `${n} day${n === 1 ? "" : "s"}`;

// The guidance record from the API as sentences. Every sentence is a statement about recorded prices.
export function guidanceLines(g) {
  if (!g || !g.enough) return [];
  const out = [];
  for (const w of [g.range_30, g.range_90]) {
    if (!w) continue;
    const span = w.covers_full_window ? `the last ${w.days} days` : `the ${days(w.days_with_prices)} recorded in the last ${w.days}`;
    if (w.position == null) out.push({ key: `r${w.days}`, text: `No change recorded in ${span}: ${fmt(w.low)} throughout.` });
    else {
      const where = w.position <= 0 ? "the lowest" : w.position >= 1 ? "the highest" : `${Math.round(w.position * 100)}% of the way from the lowest to the highest`;
      out.push({ key: `r${w.days}`, text: `Over ${span} it ranged from ${fmt(w.low)} to ${fmt(w.high)}. Today is ${where}.`, window: w });
    }
  }
  if (g.is_lowest_recorded) out.push({ key: "low", text: `This is the lowest price SmartBuyr has recorded for it, in a record that starts ${g.first_day}.` });
  else if (g.days_since_this_low != null) out.push({ key: "low", text: `It was last this low ${days(g.days_since_this_low)} ago. The lowest recorded is ${fmt(g.lowest_recorded)}.` });
  if (g.days_at_or_below > 0) out.push({ key: "stretch", text: `It has been at or below today's price for ${days(g.days_at_or_below)}.` });
  if (g.stale_days > 2) out.push({ key: "stale", text: `The newest recorded price is ${days(g.stale_days)} old, so check the store.` });
  return out;
}

// One alert, said in words.
export function alertRule(a) {
  switch (a.kind || "target") {
    case "lowest_in_days": return `Lowest price in ${a.days} days`;
    case "drop_percent": return `Drops ${a.percent}% from ${fmt(a.current_price_at_creation)}`;
    case "any_drop": return "Any price drop";
    case "back_in_stock": return "Back in stock";
    default: return `At or below ${fmt(a.target_price)}`;
  }
}

// What an alert form must hold before it is sent. Returns { body } or { field, message }.
export function alertBody(kind, values, currentPrice) {
  if (kind === "target") {
    const target = Number(values.target_price);
    if (!(target > 0)) return { field: "target_price", message: "Enter the price you are waiting for, in rupees." };
    if (currentPrice > 0 && target >= currentPrice) return { field: "target_price", message: `The price is already ${fmt(currentPrice)}. Enter a target below it.` };
    return { body: { kind, target_price: target } };
  }
  if (kind === "lowest_in_days") {
    const n = Number(values.days);
    if (!Number.isInteger(n) || n < 7 || n > 365) return { field: "days", message: "Choose a number of days between 7 and 365." };
    return { body: { kind, days: n } };
  }
  if (kind === "drop_percent") {
    const p = Number(values.percent);
    if (!(p >= 1 && p <= 90)) return { field: "percent", message: "Choose a drop between 1 and 90 percent." };
    return { body: { kind, percent: p } };
  }
  return { body: { kind } };
}

// What this browser collected before sign-in, in the shape POST /api/me/merge takes.
export function mergePayload(deviceId, saved, recent) {
  const tidy = list => (Array.isArray(list) ? list : [])
    .filter(e => e && typeof e.key === "string" && e.key)
    .map(e => ({ key: e.key, item: e.item || {}, price: Number.isFinite(Number(e.price)) ? Number(e.price) : null, at: e.at || null }));
  return { device_id: deviceId || null, saved: tidy(saved), recent: tidy(recent) };
}
