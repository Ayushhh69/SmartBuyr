// Which pages count as a product page, and the plain store address sent to SmartBuyr.
// Only the store and the product id leave the page: never the full address, the
// page contents, or anything about the person browsing.
var SB_HOSTS = {
  "www.amazon.in": "amazon",
  "amazon.in": "amazon",
  "www.flipkart.com": "flipkart",
  "flipkart.com": "flipkart",
};

function sbDetect(href, hosts) {
  var url;
  try { url = new URL(href); } catch (e) { return null; }
  var store = (hosts || SB_HOSTS)[url.host];
  if (!store) return null;
  if (store === "amazon") {
    var m = url.pathname.match(/\/(?:dp|gp\/product|gp\/aw\/d)\/([A-Z0-9]{10})(?:[/?]|$)/i);
    if (!m) return null;
    var asin = m[1].toUpperCase();
    return { store: "amazon", id: asin, url: "https://www.amazon.in/dp/" + asin };
  }
  if (store === "flipkart") {
    var pid = url.searchParams.get("pid") || "";
    var item = url.pathname.match(/^\/([^/]+)\/p\/(itm[a-z0-9]+)/i);
    if (!item || !/^[A-Z0-9]{16}$/i.test(pid)) return null;
    return { store: "flipkart", id: pid.toUpperCase(), url: "https://www.flipkart.com/" + item[1] + "/p/" + item[2] + "?pid=" + pid.toUpperCase() };
  }
  return null;
}

if (typeof module !== "undefined") module.exports = { sbDetect: sbDetect, SB_HOSTS: SB_HOSTS };
