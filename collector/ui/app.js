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
    if (!s || s.error) { note(s ? s.error : ""); return; }
    var o = s.overview || {};
    $("version").textContent = "Version " + s.version;
    $("about-version").textContent = "v" + s.version;
    $("c-npcs").textContent = o.npcs || 0;
    $("c-guards").textContent = o.guards || 0;
    $("c-objects").textContent = o.objects || 0;
    $("c-portals").textContent = o.portals || 0;
    $("c-bosses").textContent = o.bosses || 0;
    $("c-rares").textContent = o.rares || 0;
    $("c-flips").textContent = o.flips || 0;
    $("c-reports").textContent = o.reports || 0;
    $("c-sent").textContent = o.sentRecords || 0;
    $("c-pending").textContent = (o.pendingRecords || 0) + (o.pendingReports ? " + " + o.pendingReports + " reports" : "");
    $("c-last").textContent = when(o.lastUpload);
    $("game-line").textContent = s.game ? ("Reading " + (s.account || "no account with AzerothGPS yet") +
      (s.readAt ? ", last read " + when(s.readAt) : "")) : "WoW Forever wasn't found: pick its folder in Settings.";
    $("gameDot").className = "dot" + (s.game ? (s.account ? " ok" : " gold") : " bad");
    $("gameText").textContent = s.game ? (s.account ? "Reading " + s.account : "No account with AzerothGPS yet") : "WoW Forever not found";
    $("sendDot").className = "dot" + (s.autoUpload ? (s.paused ? " gold" : " ok") : "");
    $("sendText").textContent = s.autoUpload ? (s.paused ? "Sending is paused" : "Sending by itself") : "Sending is off";
    $("auto").checked = !!s.autoUpload;
    $("pause").checked = !!s.paused;
    $("pause").disabled = !s.autoUpload;
    $("auto-update").checked = !!s.autoUpdate;
    if (document.activeElement !== $("start-mode")) $("start-mode").value = s.startMode || "off";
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
    $("log-empty").hidden = (s.log || []).length > 0;
    (s.log || []).forEach(function (e) {
      var tr = document.createElement("tr");
      [when(e.at), e.ok ? e.records : "failed: " + (e.code || ""), e.ok ? e.reports : "", e.id || ""].forEach(function (v, i) {
        var td = document.createElement("td");
        td.textContent = String(v);
        if (i === 1 && !e.ok) td.className = "err";
        tr.appendChild(td);
      });
      var td = document.createElement("td");
      if (e.ok && e.id && !e.deleted) {
        var b = document.createElement("button");
        b.textContent = "Delete";
        b.className = "btn small danger";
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
    note(s.note || "");
  }

  function note(text) {
    $("note").textContent = text;
    $("note").hidden = !text;
  }

  // ---- pages (the side menu) ----
  function page(p) {
    Array.prototype.forEach.call($("nav").children, function (b) { b.classList.toggle("on", b.dataset.page === p); });
    Array.prototype.forEach.call(document.querySelectorAll(".page"), function (s) { s.classList.toggle("on", s.id === "page-" + p); });
  }
  $("nav").addEventListener("click", function (e) { var b = e.target.closest("button"); if (b) page(b.dataset.page); });

  function set(changes) { api("/api/settings", changes).then(show); }
  $("auto").addEventListener("change", function () { set({ autoUpload: this.checked }); });
  $("pause").addEventListener("change", function () { set({ paused: this.checked }); });
  $("auto-update").addEventListener("change", function () { set({ autoUpdate: this.checked }); });
  $("credit-save").addEventListener("click", function () { set({ credit: $("credit").value }); });
  $("account").addEventListener("change", function () { set({ account: this.value }); });
  $("start-mode").addEventListener("change", function () { set({ startMode: this.value }); });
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

  // ---- the borderless window's title bar (pywebview's window only; Edge's window has its own) ----
  var MAX_ICON = '<rect x="2.5" y="2.5" width="7" height="7" rx="1"/>';
  var RESTORE_ICON = '<rect x="2.5" y="4" width="5.5" height="5.5" rx="1"/><path d="M4.5 4V3a.5.5 0 0 1 .5-.5h4a.5.5 0 0 1 .5.5v4a.5.5 0 0 1-.5.5H8"/>';
  function setUpTitleBar() {
    var w = window.pywebview && window.pywebview.api;
    if (!w || !w.toggle_maximize || document.body.classList.contains("framed")) return;
    document.body.classList.add("framed");
    $("titlebar").hidden = false;
    $("tbMin").addEventListener("click", function () { w.minimize(); });
    $("tbMax").addEventListener("click", function () { w.toggle_maximize(); });
    $("tbClose").addEventListener("click", function () { w.close(); });
    var icon = function () {
      Promise.resolve(w.maximized()).then(function (m) {
        $("tbMaxIcon").innerHTML = m ? RESTORE_ICON : MAX_ICON;  // (our own fixed markup)
        $("tbMax").title = m ? "Restore" : "Maximize";
      });
    };
    window.addEventListener("resize", icon);
    icon();
    // Pressing the title bar (or the logo) moves the window as Windows does; a second press soon after maximizes.
    var last = { t: 0, x: 0, y: 0 };
    var press = function (e) {
      if (e.button !== 0 || e.target.closest(".tb-buttons")) return;
      e.preventDefault();
      var twice = e.timeStamp - last.t < 450 && Math.abs(e.screenX - last.x) < 6 && Math.abs(e.screenY - last.y) < 6;
      last = twice ? { t: 0, x: 0, y: 0 } : { t: e.timeStamp, x: e.screenX, y: e.screenY };
      if (twice) w.toggle_maximize(); else w.drag();
    };
    $("titlebar").addEventListener("mousedown", press);
    document.querySelector(".brand").addEventListener("mousedown", press);
  }
  window.addEventListener("pywebviewready", setUpTitleBar);
  setUpTitleBar();

  function poll() { api("/api/state").then(show).catch(function () {}); }
  poll();
  setInterval(poll, 5000);
})();
