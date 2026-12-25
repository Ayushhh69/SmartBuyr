(function () {
  var style = document.createElement("style");
  style.textContent = SB_CSS;
  document.head.appendChild(style);
  var form = document.getElementById("form"), status = document.getElementById("status");
  chrome.storage.sync.get({ apiBase: "", appBase: "" }, function (s) {
    form.apiBase.value = s.apiBase; form.appBase.value = s.appBase === s.apiBase ? "" : s.appBase;
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var api, app;
    try { api = new URL(form.apiBase.value.trim()); app = form.appBase.value.trim() ? new URL(form.appBase.value.trim()) : api; }
    catch (err) { status.textContent = "That is not a full web address. Include https://"; return; }
    var local = api.hostname === "localhost" || api.hostname === "127.0.0.1";
    if (api.protocol !== "https:" && !local) { status.textContent = "Use an https address (http is accepted only for localhost)."; return; }
    // Ask for access to this one address. Chrome shows its own prompt.
    var pattern = api.protocol + "//" + api.hostname + "/*";
    chrome.permissions.request({ origins: [pattern] }, function (granted) {
      if (!granted) { status.textContent = "Without access to " + api.origin + " the extension cannot ask SmartBuyr anything. Nothing was saved."; return; }
      chrome.storage.sync.set({ apiBase: api.origin, appBase: app.origin }, function () { status.textContent = "Saved. Open a product page on Amazon.in or Flipkart."; });
    });
  });
})();
