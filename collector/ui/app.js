(function () {
  "use strict";
  var token = location.hash.slice(1);
  var $ = function (id) { return document.getElementById(id); };

  function api(path, body) {
    return fetch(path, {
      method: body ? "POST" : "GET",
      headers: { "X-Token": token, "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined
    }).then(function (r) { return r.json(); });
  }

  function when(t) {
    if (!t) return "Never";
    var d = new Date(t * 1000);
    return d.toLocaleDateString() + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function show(s) {
    if (!s || s.error) { $("note").textContent = s ? s.error : ""; return; }
    var o = s.overview || {};
    $("version").textContent = "v" + s.version;
    $("c-npcs").textContent = o.npcs || 0;
    $("c-guards").textContent = o.guards || 0;
    $("c-objects").textContent = o.objects || 0;
    $("c-reports").textContent = o.reports || 0;
    $("c-sent").textContent = o.sentRecords || 0;
    $("c-pending").textContent = (o.pendingRecords || 0) + (o.pendingReports ? " + " + o.pendingReports + " reports" : "");
    $("c-last").textContent = when(o.lastUpload);
    $("game-line").textContent = s.game ? ("Reading " + (s.account || "no account with AzerothGPS yet") +
      (s.readAt ? ", last read " + when(s.readAt) : "")) : "WoW Forever wasn't found: pick its folder in Settings.";
    $("auto").checked = !!s.autoUpload;
    $("pause").checked = !!s.paused;
    $("pause").disabled = !s.autoUpload;
    $("auto-update").checked = !!s.autoUpdate;
    if (document.activeElement !== $("credit")) $("credit").value = s.credit || "";
    if (document.activeElement !== $("game")) $("game").value = s.game || "";
    var sel = $("account");
    sel.textContent = "";
    (s.accounts || []).forEach(function (a) {
      var o2 = document.createElement("option");
      o2.value = o2.textContent = a;
      o2.selected = a === s.account;
      sel.appendChild(o2);
    });
    var log = $("log");
    log.textContent = "";
    (s.log || []).forEach(function (e) {
      var tr = document.createElement("tr");
      [when(e.at), e.ok ? e.records : "failed: " + (e.code || ""), e.ok ? e.reports : "", e.id || ""].forEach(function (v) {
        var td = document.createElement("td");
        td.textContent = String(v);
        tr.appendChild(td);
      });
      var td = document.createElement("td");
      if (e.ok && e.id && !e.deleted) {
        var b = document.createElement("button");
        b.textContent = "Delete";
        b.addEventListener("click", function () { api("/api/delete", { id: e.id }).then(show); });
        td.appendChild(b);
      } else if (e.deleted) td.textContent = "deleted";
      tr.appendChild(td);
      log.appendChild(tr);
    });
    var u = s.update || {};
    $("update-note").textContent = {
      off: "Updates start once the app's public page is up.", current: "You have the newest version.",
      available: "Version " + u.version + " is out.", ready: "Version " + u.version + " is ready: restart the app.",
      failed: "The check didn't work (" + (u.why || "") + ")."
    }[u.state] || "";
    $("note").textContent = s.note || "";
  }

  function set(changes) { api("/api/settings", changes).then(show); }
  $("auto").addEventListener("change", function () { set({ autoUpload: this.checked }); });
  $("pause").addEventListener("change", function () { set({ paused: this.checked }); });
  $("auto-update").addEventListener("change", function () { set({ autoUpdate: this.checked }); });
  $("credit-save").addEventListener("click", function () { set({ credit: $("credit").value }); });
  $("account").addEventListener("change", function () { set({ account: this.value }); });
  $("game-save").addEventListener("click", function () { set({ game: $("game").value }); });
  $("send-now").addEventListener("click", function () {
    $("send-note").textContent = "Sending...";
    api("/api/send", {}).then(function (s) {
      var e = s.entry;
      $("send-note").textContent = !e ? "Nothing new to send." : e.ok ? "Sent." : "It didn't go (" + e.code + "): tried again soon.";
      show(s);
    });
  });
  $("check-update").addEventListener("click", function () { api("/api/update", {}).then(show); });

  function poll() { api("/api/state").then(show).catch(function () {}); }
  poll();
  setInterval(poll, 5000);
})();
