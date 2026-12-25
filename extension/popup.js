// The popup shows the same record as the panel, for the tab you are on. With
// "activeTab" the extension can read that tab's address only after you click its icon.
(function () {
  var style = document.createElement("style");
  style.textContent = SB_CSS;
  document.head.appendChild(style);
  var root = document.getElementById("root");
  var found = null;

  function ask(type) {
    return new Promise(function (resolve) {
      chrome.runtime.sendMessage({ type: type, url: found.url }, function (reply) {
        resolve(reply || { status: "error", message: "The extension did not answer. Close this and try again." });
      });
    });
  }
  function show(state) {
    sbRender(root, state, {
      options: function () { chrome.runtime.openOptionsPage(); },
      retry: load,
      track: function () { show({ status: "untracked", busy: true }); ask("track").then(show); },
    });
  }
  function load() { show({ status: "loading" }); ask("lookup").then(show); }

  // ?url= lets the popup be opened as an ordinary page for a given product address.
  var given = new URLSearchParams(location.search).get("url");
  function start(href) {
    found = sbDetect(href || "");
    if (!found) { show({ status: "none" }); return; }
    load();
  }
  if (given) start(given);
  else chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) { start(tabs && tabs[0] && tabs[0].url); });
})();
