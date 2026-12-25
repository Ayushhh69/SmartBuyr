// The only place the extension talks to the network, and only to the SmartBuyr
// address set in the options. Nothing is sent anywhere else and no code is loaded
// from the network.
const DEFAULTS = { apiBase: "", appBase: "" };

async function settings() {
  const s = await chrome.storage.sync.get(DEFAULTS);
  return { apiBase: (s.apiBase || "").replace(/\/+$/, ""), appBase: (s.appBase || "").replace(/\/+$/, "") };
}

async function call(path, init) {
  const { apiBase } = await settings();
  if (!apiBase) return { ok: false, setup: true, message: "No SmartBuyr address is set." };
  let res;
  try {
    res = await fetch(apiBase + path, { ...init, credentials: "omit", headers: { Accept: "application/json", ...(init && init.headers) } });
  } catch (e) {
    return { ok: false, message: "SmartBuyr could not be reached at " + apiBase + ". Check the address in the options and that the site is allowed." };
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) {
    const detail = data && typeof data.detail === "string" ? data.detail : "SmartBuyr answered with an error (" + res.status + ").";
    return { ok: false, status: res.status, message: detail };
  }
  return { ok: true, data };
}

function points(history) {
  const rows = (history && history.data) || [];
  return rows.map(r => {
    const at = String(r.timestamp || "");
    return { t: Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(at) ? at : at + "Z"), price: Number(r.price) };
  }).filter(p => isFinite(p.t) && isFinite(p.price)).sort((a, b) => a.t - b.t);
}

async function describe(product, extra) {
  const { appBase } = await settings();
  const h = await call("/api/price-history/" + encodeURIComponent(product._id) + "?days=90");
  return { status: "tracked", product, points: h.ok ? points(h.data) : [],
    appUrl: appBase ? appBase + "/?view=product&pid=" + encodeURIComponent(product._id) : "", ...extra };
}

async function handle(msg) {
  if (msg && msg.type === "options") { chrome.runtime.openOptionsPage(); return { status: "setup" }; }
  if (!msg || typeof msg.url !== "string") return { status: "error", message: "Nothing to look up." };
  if (msg.type === "lookup") {
    const r = await call("/api/track/lookup?url=" + encodeURIComponent(msg.url));
    if (r.setup) return { status: "setup" };
    if (!r.ok) return { status: "error", message: r.message };
    return r.data.tracked ? describe(r.data.product) : { status: "untracked" };
  }
  if (msg.type === "track") {
    const r = await call("/api/track", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: msg.url }) });
    if (r.setup) return { status: "setup" };
    if (!r.ok) return { status: "error", message: r.message };
    return describe(r.data.product, { justTracked: true });
  }
  return { status: "error", message: "Unknown request." };
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  handle(msg).then(reply, e => reply({ status: "error", message: String(e && e.message || e) }));
  return true;
});
