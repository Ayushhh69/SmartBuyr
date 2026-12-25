// Shared between the popup and the panel on the page. Builds DOM nodes only:
// no innerHTML, so nothing from the API is ever parsed as markup.
function sbEl(tag, props, children) {
  var node = document.createElement(tag);
  Object.keys(props || {}).forEach(function (k) {
    if (k === "text") node.textContent = props[k];
    else if (k === "class") node.className = props[k];
    else node.setAttribute(k, props[k]);
  });
  (children || []).forEach(function (c) { if (c) node.appendChild(c); });
  return node;
}

function sbRupees(n) {
  return typeof n === "number" && isFinite(n) ? "₹" + Math.round(n).toLocaleString("en-IN") : "No price";
}

function sbSpark(points) {
  var ns = "http://www.w3.org/2000/svg", w = 260, h = 56, pad = 4;
  var svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 " + w + " " + h);
  svg.setAttribute("class", "sb-spark");
  svg.setAttribute("role", "img");
  var prices = points.map(function (p) { return p.price; });
  var lo = Math.min.apply(null, prices), hi = Math.max.apply(null, prices);
  svg.setAttribute("aria-label", "Recorded price, " + points.length + " points, from " + sbRupees(lo) + " to " + sbRupees(hi));
  var t0 = points[0].t, t1 = points[points.length - 1].t;
  var d = points.map(function (p, i) {
    var x = t1 === t0 ? w / 2 : pad + (w - 2 * pad) * (p.t - t0) / (t1 - t0);
    var y = hi === lo ? h / 2 : pad + (h - 2 * pad) * (1 - (p.price - lo) / (hi - lo));
    return (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
  }).join(" ");
  var path = document.createElementNS(ns, "path");
  path.setAttribute("d", d);
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "1.5");
  path.setAttribute("stroke-linejoin", "round");
  svg.appendChild(path);
  return svg;
}

// state: { status: "setup" | "loading" | "error" | "untracked" | "tracked" | "none", ... }
function sbRender(root, state, actions) {
  while (root.firstChild) root.removeChild(root.firstChild);
  var body = [];
  if (state.status === "setup") {
    body.push(sbEl("p", { class: "sb-line", text: "Tell the extension where your SmartBuyr runs." }));
    body.push(sbButton("Open options", "sb-setup", actions.options));
  } else if (state.status === "none") {
    body.push(sbEl("p", { class: "sb-line", text: "Open a product page on Amazon.in or Flipkart to see its recorded prices." }));
  } else if (state.status === "loading") {
    body.push(sbEl("p", { class: "sb-line", "data-sb": "loading", text: "Looking this product up…" }));
  } else if (state.status === "error") {
    body.push(sbEl("p", { class: "sb-line sb-error", "data-sb": "error", role: "alert", text: state.message }));
    body.push(sbButton("Try again", "sb-retry", actions.retry));
  } else if (state.status === "untracked") {
    body.push(sbEl("p", { class: "sb-line", "data-sb": "untracked", text: "SmartBuyr has no price record for this product yet." }));
    body.push(sbButton(state.busy ? "Starting…" : "Track this", "sb-track", actions.track, state.busy));
  } else if (state.status === "tracked") {
    var p = state.product, pts = state.points || [];
    body.push(sbEl("p", { class: "sb-price", "data-sb": "price", text: sbRupees(p.current_price) }));
    body.push(sbEl("p", { class: "sb-line sb-quiet", text: "Recorded by SmartBuyr" + (p.last_checked_at ? " on " + new Date(p.last_checked_at + "Z").toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "") + ". The store's page is the price you pay." }));
    if (pts.length >= 2) {
      body.push(sbSpark(pts));
      body.push(sbEl("p", { class: "sb-line", "data-sb": "range", text: "Lowest " + sbRupees(p.lowest_price) + ", highest " + sbRupees(p.highest_price) + ", over " + pts.length + " recorded prices." }));
    } else {
      body.push(sbEl("p", { class: "sb-line", "data-sb": "thin", text: "Not enough history yet to draw a line. SmartBuyr has only just started recording this price." }));
    }
    if (state.justTracked) body.push(sbEl("p", { class: "sb-line", "data-sb": "tracking", role: "status", text: "Tracking started." }));
    if (state.appUrl) body.push(sbEl("a", { class: "sb-link", "data-sb": "open", href: state.appUrl, target: "_blank", rel: "noopener", text: "Open in SmartBuyr to set an alert" }));
  }
  root.appendChild(sbEl("div", { class: "sb-body" }, body));

  function sbButton(label, id, fn, busy) {
    var b = sbEl("button", { class: "sb-button", type: "button", "data-sb": id, text: label });
    if (busy) b.disabled = true;
    b.addEventListener("click", fn);
    return b;
  }
}

var SB_CSS = [
  ":host, .sb-root { font: 14px/1.45 system-ui, -apple-system, 'Segoe UI', sans-serif; color: #1c1b19; }",
  ".sb-card { background: #fbfaf7; border: 1px solid #d9d5cc; border-radius: 6px; padding: 14px 16px; width: 292px; box-sizing: border-box; }",
  ".sb-head { display: flex; justify-content: space-between; align-items: center; margin: 0 0 8px; }",
  ".sb-name { font-weight: 600; font-size: 13px; margin: 0; }",
  ".sb-close { all: unset; cursor: pointer; min-width: 32px; min-height: 32px; text-align: center; font-size: 18px; line-height: 32px; border-radius: 4px; }",
  ".sb-price { font-size: 26px; font-weight: 600; margin: 0 0 2px; font-variant-numeric: tabular-nums; }",
  ".sb-line { margin: 0 0 8px; }",
  ".sb-quiet { color: #5c5850; font-size: 12px; }",
  ".sb-error { color: #9a2b1a; }",
  ".sb-spark { display: block; width: 100%; height: 56px; margin: 4px 0 6px; color: #1c1b19; }",
  ".sb-button { font: inherit; font-weight: 600; min-height: 40px; padding: 0 16px; border-radius: 4px; border: 1px solid #1c1b19; background: #1c1b19; color: #fbfaf7; cursor: pointer; }",
  ".sb-button:disabled { opacity: .6; cursor: default; }",
  ".sb-link { color: #1c1b19; text-decoration: underline; text-underline-offset: 3px; }",
  ".sb-button:focus-visible, .sb-link:focus-visible, .sb-close:focus-visible { outline: 2px solid #1c1b19; outline-offset: 2px; }",
].join("\n");
