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

  // A failed upload's note (the app's own uploadNote): "warn" (the site's upload limit) is yellow, "error" red.
  var LIMIT_LOG = { hour: "slowed: hourly limit", day: "slowed: daily limit", site: "slowed: site's daily limit" };
  var sendNoteLive = false;  // (the send note shows the upload note: kept current on each poll)
  function sendNote(text, kind) {
    $("send-note").textContent = text;
    $("send-note").className = kind === "warn" ? "warn" : kind === "error" ? "err" : "dim";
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
    // Every account with AzerothGPS is read and sent (0.1.10): the tiles are their totals, a line each below.
    var accts = s.accounts || [], reading = accts.length === 1 ? "Reading " + accts[0]
      : accts.length ? "Reading " + accts.length + " accounts" : "";
    $("game-line").textContent = s.game ? ((reading || "Reading no account with AzerothGPS yet") +
      (s.readAt ? ", last read " + when(s.readAt) : "")) : "WoW Forever wasn't found: pick its folder in Settings.";
    $("gameDot").className = "dot" + (s.game ? (accts.length ? " ok" : " gold") : " bad");
    $("gameText").textContent = s.game ? (reading || "No account with AzerothGPS yet") : "WoW Forever not found";
    var lines = s.accountLines || [], list = $("account-lines");
    list.textContent = "";
    $("accounts-head").hidden = list.hidden = lines.length < 2;
    lines.forEach(function (a) {
      var li = document.createElement("li"), name = document.createElement("strong");
      name.textContent = a.account;
      li.appendChild(name);
      li.appendChild(document.createTextNode(": " + a.records + (a.records === 1 ? " record, " : " records, ") + (a.pendingRecords || 0) +
        " waiting to send, last upload " + when(a.lastUpload)));
      list.appendChild(li);
    });
    $("sendDot").className = "dot" + (s.autoUpload ? (s.paused ? " gold" : " ok") : "");
    $("sendText").textContent = s.autoUpload ? (s.paused ? "Sending is paused" : "Sending by itself") : "Sending is off";
    $("auto").checked = !!s.autoUpload;
    $("pause").checked = !!s.paused;
    $("pause").disabled = !s.autoUpload;
    $("auto-update").checked = !!s.autoUpdate;
    if (document.activeElement !== $("send-every")) $("send-every").value = s.sendEvery || "15m";
    if (document.activeElement !== $("send-early")) $("send-early").value = s.sendEarlyAt ? String(s.sendEarlyAt) : "";
    $("send-every").disabled = $("send-early").disabled = !s.autoUpload;
    $("send-status").textContent = s.sendStatus || "";
    if (document.activeElement !== $("start-mode")) $("start-mode").value = s.startMode || "off";
    if (document.activeElement !== $("credit")) $("credit").value = s.credit || "";
    if (document.activeElement !== $("game")) $("game").value = s.game || "";
    $("accounts-read").textContent = accts.length ? accts.join(", ") : "None with AzerothGPS yet";
    var log = $("log");
    log.textContent = "";
    $("log-empty").hidden = (s.log || []).length > 0;
    (s.log || []).forEach(function (e) {
      var tr = document.createElement("tr");
      var slowed = !e.ok && e.code === "slow-down";
      var what = e.ok ? e.records : slowed ? (LIMIT_LOG[e.limit] || "slowed down") : "failed: " + (e.code || "");
      [when(e.at), what, e.ok ? e.reports : "", e.id || ""].forEach(function (v, i) {
        var td = document.createElement("td");
        td.textContent = String(v);
        if (i === 1 && !e.ok) td.className = slowed ? "warn" : "err";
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
    updateBadge(s);
    var up = s.uploadNote;
    if (s.note) note(s.note);
    else note(up ? up.text : "", up && up.kind);
    if (sendNoteLive) {
      if (up) sendNote(up.text, up.kind);
      else { sendNote("", ""); sendNoteLive = false; }
    }
  }

  // The Overview's update badge: a newer release (Update And Relaunch), its download and install (yellow), a failure
  // (red, Try Again). Nothing when this version is the newest.
  function updateBadge(s) {
    var u = s.update || {}, job = s.updateJob, text = "", cls = "", button = "";
    if (job && job.state === "downloading") {
      text = "Downloading " + job.version + (job.pct != null ? ": " + job.pct + "%" : "...");
      cls = "busy";
    } else if (job && job.state === "checking") {
      text = "Checking the download...";
      cls = "busy";
    } else if (job && job.state === "installing") {
      text = "Installing " + job.version + ". The app restarts in a moment.";
      cls = "busy";
    } else if (job && job.state === "failed") {
      text = "The update didn't work: " + job.why + ".";
      cls = "failed";
      button = "Try Again";
    } else if ((u.state === "available" || u.state === "ready") && u.version) {
      text = "Update available: " + u.version;
      button = "Update And Relaunch";
    }
    $("update-badge").hidden = !text;
    $("update-badge").className = "update-badge" + (cls ? " " + cls : "");
    $("update-text").textContent = text;
    $("update-now").hidden = !button;
    $("update-now").textContent = button;
  }

  function note(text, kind) {
    $("note").textContent = text;
    $("note").className = "note" + (kind === "warn" ? " warn" : "");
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
  $("start-mode").addEventListener("change", function () { set({ startMode: this.value }); });
  $("send-every").addEventListener("change", function () { set({ sendEvery: this.value }); });
  $("send-early").addEventListener("change", function () {
    var v = this.value.trim();
    set({ sendEarlyAt: v === "" ? 0 : (/^\d+$/.test(v) ? parseInt(v, 10) : v) });
  });
  $("game-save").addEventListener("click", function () { set({ game: $("game").value }); });
  $("send-now").addEventListener("click", function () {
    sendNoteLive = false;
    sendNote("Sending...", "");
    api("/api/send", {}).then(function (s) {
      var e = s.entry, up = s.uploadNote;
      if (e && e.ok) sendNote("Sent.", "");
      else if (up) { sendNote(up.text, up.kind); sendNoteLive = true; }  // (failed, or still waiting out a limit)
      else sendNote(e ? "It didn't go (" + e.code + ")." : "Nothing new to send.", e ? "error" : "");
      show(s);
    });
  });
  $("update-now").addEventListener("click", function () {
    this.disabled = true;
    api("/api/update-now", {}).then(function (s) { $("update-now").disabled = false; show(s); });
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
