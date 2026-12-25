// Runs on Amazon.in and Flipkart pages. On a product page it adds one small panel
// (in a closed-off shadow root, so the store's page and this panel cannot restyle
// each other). It reads nothing from the page except its address.
(function () {
  var host = null, root = null, current = "", dismissed = "";

  function ask(type, url, extra) {
    return new Promise(function (resolve) {
      chrome.runtime.sendMessage({ type: type, url: url }, function (reply) {
        resolve(reply ? Object.assign(reply, extra || {}) : { status: "error", message: "The SmartBuyr extension is restarting. Reload this page." });
      });
    });
  }

  function mount() {
    if (host) return;
    host = document.createElement("div");
    host.id = "smartbuyr-panel";
    host.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483000;";
    var shadow = host.attachShadow({ mode: "open" });
    shadow.appendChild(sbEl("style", { text: SB_CSS }));
    var close = sbEl("button", { class: "sb-close", type: "button", "aria-label": "Hide SmartBuyr panel", "data-sb": "close", text: "×" });
    close.addEventListener("click", function () { dismissed = current; unmount(); });
    root = sbEl("div", {});
    shadow.appendChild(sbEl("section", { class: "sb-card", "aria-label": "SmartBuyr price history" }, [
      sbEl("div", { class: "sb-head" }, [sbEl("p", { class: "sb-name", text: "SmartBuyr" }), close]), root]));
    document.documentElement.appendChild(host);
  }
  function unmount() { if (host) { host.remove(); host = null; root = null; } }

  function show(found, state) {
    if (!root || current !== found.url) return;
    sbRender(root, state, {
      options: function () { chrome.runtime.sendMessage({ type: "options", url: "" }); },
      retry: function () { load(found); },
      track: function () {
        show(found, { status: "untracked", busy: true });
        ask("track", found.url).then(function (s) { show(found, s); });
      },
    });
  }
  function load(found) {
    show(found, { status: "loading" });
    ask("lookup", found.url).then(function (s) { show(found, s); });
  }

  function check() {
    var found = sbDetect(location.href);
    var key = found ? found.url : "";
    if (key === current) return;
    current = key;
    if (!found || dismissed === key) { unmount(); return; }
    mount();
    load(found);
  }

  check();
  // Both stores change the address without a full page load.
  window.addEventListener("popstate", check);
  setInterval(check, 1500);
})();
