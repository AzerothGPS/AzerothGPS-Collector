"""The app's local API and window files (127.0.0.1 only, a token per start)."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import APP_NAME, VERSION, collect, game, seen, selfupdate, startup
from .config import DEFAULTS, Config

UI_DIR = Path(__file__).resolve().parent / "ui"
TICK = 30  # seconds between looks at the saved file
UPDATE_TICK = 30 * 60  # seconds between update checks while running (each one asks GitHub at most every selfupdate.EVERY)
# 0.1.13: "Send at most every" (config "sendEvery"): seconds between the starts of two sends; "exit" waits until WoW
# Forever's client isn't running. Every logout, reload or character swap rewrites the saved file, and sending each
# one right away used up the site's 6 uploads an hour and 20 a day. The setting only delays when a send starts: the
# site's limits, its slow-down and the uploads' size filling (collect.Sender) are as they were.
SEND_EVERY = {"now": 0, "15m": 15 * 60, "1h": 60 * 60, "exit": None}
SEND_EARLY_MAX = 100_000


class App:
    def __init__(self, config: Config, game_override: str | None = None):
        self.config = config
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.sender = collect.Sender(config.folder)
        self.game = Path(game_override) if game_override else (Path(config["game"]) if config["game"] else None)
        if not self.game or not game.is_game_dir(self.game):
            found = game.find_game_dirs()
            self.game = found[0] if found else None
        # (0.1.10: every account with an AzerothGPS saved file is read and uploaded, each on its own: {account: ...})
        self.stores, self.read_ats, self.notes = {}, {}, {}
        self.update_state = {"state": "off"}
        self.update_job = None  # (Update And Relaunch: {state: downloading/checking/installing/failed, version, ...})
        self.quit_app = lambda: os._exit(0)  # (the window's Quit, once it's open: __main__)
        self.show_window = None  # (the window's hooks, once it's open: __main__)
        self.has_tray = lambda: False
        self.start_waiter = None  # (the app as installed: "When WoW Forever starts" starts its helper now: __main__)
        # (a send: once one starts, every account's batches go, tick by tick, until nothing new is left; the next one
        # starts "Send at most every" after this one started. From the log, so a restart doesn't send at once.)
        self.send_started = max((e.get("at") or 0 for e in self.sender.state["log"] if e.get("ok")), default=0.0)
        self.sending = False
        self.wow_running = lambda: game.wow_pid(self.game) is not None  # (read only, no admin: procs.py)

    def send_every(self) -> str:
        """Settings' "Send at most every": "now", "15m", "1h" or "exit" (anything else: the default)."""
        v = self.config["sendEvery"]
        return v if v in SEND_EVERY else DEFAULTS["sendEvery"]

    def send_early_at(self) -> int:
        """ "or sooner when this many records are waiting": 0 is off."""
        v = self.config["sendEarlyAt"]
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            return DEFAULTS["sendEarlyAt"]
        return min(v, SEND_EARLY_MAX)

    def waiting(self) -> tuple[int, int]:
        """(records, reports) not sent yet, over every account read."""
        recs = reps = 0
        for a, data in self.stores.items():
            if data:
                r, p = self.sender.pending(data, a)
                recs, reps = recs + len(r), reps + len(p)
        return recs, reps

    def send_due(self, now: float, recs: int, reps: int) -> bool:
        """Whether the app sends now, by itself: something new waits, and a send is under way, or the early count is
        reached, or "Send at most every" says so (Right away; the time since the last send started; the game closed)."""
        if not recs and not reps:
            return False
        if self.sending:
            return True
        early = self.send_early_at()
        if early and recs >= early:
            return True
        every = self.send_every()
        if every == "exit":
            return not self.wow_running()
        return now - self.send_started >= SEND_EVERY[every]

    def send(self, now: float | None = None) -> dict | None:
        """One round of uploads (upload(): a batch from each account); a send starting now is remembered, and it's
        over once nothing new is left."""
        now = time.time() if now is None else now
        if not self.sending:
            self.send_started, self.sending = now, True
        entry = self.upload()
        if not any(self.waiting()):
            self.sending = False
        return entry

    def send_status(self, now: float, recs: int, reps: int) -> str:
        """The Sending panel's line: when the next send is, and what's waiting."""
        if not self.config["autoUpload"] or self.config["paused"]:
            return ""
        if not recs and not reps:
            return "Nothing new waiting to send."
        what = [f"{recs} record{'' if recs == 1 else 's'}"] if recs else []
        what += [f"{reps} report{'' if reps == 1 else 's'}"] if reps else []
        tail = f" ({' and '.join(what)} waiting)"
        left = 0.0
        every = self.send_every()
        if not self.send_due(now, recs, reps):
            if every == "exit":
                return "Sends when you close the game" + tail
            left = self.send_started + SEND_EVERY[every] - now
        left = max(left, self.sender.retry_at - now)  # (the site's limit or a failure's wait, when longer)
        if left <= 0:
            return "Sending shortly" + tail
        return f"Next send in about {collect.wait_text(left)}" + tail

    def start_mode(self) -> str:
        """Settings' "Start the app": "wow" (When WoW Forever starts), "windows" or "off" (startup.py)."""
        try:
            return startup.mode()
        except OSError:
            return "off"

    def accounts(self) -> list[str]:
        """Every account of the game with an AzerothGPS saved file: all are read and uploaded. (0.1.9 read one, the
        first alphabetically when none was set: a new account's file switched it away from the one played.)"""
        return collect.accounts(self.game) if self.game else []

    def refresh(self) -> None:
        """Each account's saved file read when it's steady (WoW not writing it); an account gone is let go."""
        accts = self.accounts()
        for gone in set(self.stores) - set(accts):
            self.stores.pop(gone, None)
            self.read_ats.pop(gone, None)
        for gone in set(self.notes) - set(accts):
            self.notes.pop(gone, None)
        for a in accts:
            p = collect.saved_file(self.game, a)
            if p.is_file() and collect.steady(p):
                try:
                    self.stores[a], self.read_ats[a] = collect.read(p), time.time()
                    self.notes.pop(a, None)
                except Exception as e:  # noqa: BLE001 - shown, not a crash
                    self.notes[a] = f"Couldn't read {a}'s saved file: {type(e).__name__}"

    @property
    def read_at(self) -> float | None:
        return max(self.read_ats.values(), default=None)

    @property
    def note(self) -> str:
        return " ".join(self.notes[a] for a in sorted(self.notes))

    def tick(self) -> None:
        with self.lock:
            self.refresh()
            if self.config["autoUpload"] and not self.config["paused"]:
                now = time.time()
                if self.send_due(now, *self.waiting()):
                    self.send(now)

    def upload(self) -> dict | None:
        """One batch from each account with something to send (Sender.upload, a failure stopping the rest: the wait
        is the connection's); when one went, AzerothGPS is told for each account that sent or has nothing left
        (seen.py's CollectorSeen.lua). The last entry that went, else the last one made."""
        last_ok = last = None
        went = {}  # (account: its upload's time)
        for a in sorted(self.stores):
            data = self.stores[a]
            if not data:
                continue
            entry = self.sender.upload(data, self.config["credit"], self.config["install"], account=a)
            if not entry:
                continue
            last = entry
            if not entry.get("ok"):
                break
            last_ok = entry
            went[a] = entry["at"]
        if last_ok:
            # (0.1.11: a record another account sent isn't sent again, so an account can have nothing left without an
            # upload of its own: it's told too, first, so the top level stays the account uploaded last)
            idle = [a for a in sorted(self.stores) if a not in went and self.stores[a]
                    and not self.sender.pending(self.stores[a], a)[0]]
            for a in idle + list(went):
                try:
                    seen.tell_addon(self.known_games(), self.stores[a], self.sender.all_marks(),
                                    went.get(a, last_ok["at"]), self.config.folder)
                except Exception as e:  # noqa: BLE001 - never stops the uploads
                    seen.log(self.config.folder, f"couldn't tell AzerothGPS: {type(e).__name__}: {e}")
        return last if (last and not last.get("ok")) else last_ok

    def known_games(self) -> list:
        """The game folder set in the app, then every other WoW Forever folder found on this PC."""
        found = []
        try:
            found = game.find_game_dirs()
        except OSError:
            pass
        return [self.game, *found]

    def run_scheduler(self) -> None:
        while not self.stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                pass
            self.stop.wait(TICK)

    def check_updates(self, get=None) -> None:
        """The check while running: an update found shows on the Overview (and is staged when auto-update is on)."""
        if self.update_job and self.update_job.get("state") != "failed":
            return
        st = selfupdate.check(self.config, get=get or selfupdate._get)
        if st.get("state") != "recent":
            self.update_state = st

    def run_update_checks(self) -> None:
        while not self.stop.wait(UPDATE_TICK):
            try:
                self.check_updates()
            except Exception:  # noqa: BLE001
                pass

    def update_now(self, get=None, apply=None, later=None) -> None:
        """Update And Relaunch, on a thread of its own: download, check, install, quit (the new version starts)."""
        if self.update_job and self.update_job.get("state") != "failed":
            return
        version = (self.update_state or {}).get("version") or ""
        job = self.update_job = {"state": "downloading", "version": version, "pct": None}

        def progress(done, total):
            if total > 1024 * 1024:  # (the Setup exe or the zip, not the small files)
                job["pct"] = min(100, int(done * 100 / total))
                if done >= total:
                    job["state"] = "checking"

        fetch = get or (lambda url, limit: selfupdate._get(url, limit, progress))

        def run():
            try:
                st = selfupdate.prepare(self.config, fetch)
            except Exception as e:  # noqa: BLE001 - shown in the badge
                st = {"state": "failed", "why": "no connection" if isinstance(e, OSError) else type(e).__name__}
            if st.get("state") == "current":
                self.update_job, self.update_state = None, st
                return
            if st.get("state") != "ready":
                why = st.get("why") or "the release has no installer yet"
                self.update_job = {"state": "failed", "version": version, "why": why}
                return
            self.update_state = st
            self.update_job = {"state": "installing", "version": st["version"]}
            if (apply or selfupdate.apply)(Path(st["path"]), self.config.folder):
                (later or (lambda: threading.Timer(1.5, self.quit_app).start()))()
            else:
                self.update_job = {"state": "failed", "version": st["version"],
                                   "why": "this copy can't install updates (it isn't the built app)"}

        threading.Thread(target=run, daemon=True).start()

    def state(self) -> dict:
        total, lines = collect.overview_all(self.stores, self.sender)
        for ln in lines:
            ln["readAt"] = self.read_ats.get(ln["account"])
        auto = self.config["autoUpload"] and not self.config["paused"]
        return {"app": APP_NAME, "version": VERSION, "game": str(self.game) if self.game else None,
                "accounts": self.accounts(), "accountLines": lines,
                "autoUpload": self.config["autoUpload"], "paused": self.config["paused"],
                "credit": self.config["credit"], "autoUpdate": self.config["autoUpdate"],
                "sendEvery": self.send_every(), "sendEarlyAt": self.send_early_at(),
                "sendStatus": self.send_status(time.time(), total["pendingRecords"], total["pendingReports"]),
                "overview": total, "readAt": self.read_at,
                "log": list(reversed(self.sender.state["log"][-50:])), "note": self.note, "update": self.update_state,
                "updateJob": self.update_job,
                "uploadNote": collect.upload_note(self.sender.failed, time.time(), auto),
                "startMode": self.start_mode(), "tray": bool(self.has_tray())}

    def handle(self, method: str, path: str, body: dict):
        if path == "/api/state":
            return self.state()
        if method != "POST":
            return {"error": "method"}
        if path == "/api/settings":
            changes = {}
            for k in ("autoUpload", "paused", "autoUpdate"):
                if isinstance(body.get(k), bool):
                    changes[k] = body[k]
            if body.get("sendEvery") in SEND_EVERY:
                changes["sendEvery"] = body["sendEvery"]
            if "sendEarlyAt" in body:  # (a number; blank, None or 0: off)
                v = body["sendEarlyAt"]
                if v in ("", None):
                    v = 0
                if isinstance(v, str) and v.strip().isdigit():
                    v = int(v.strip())
                if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= SEND_EARLY_MAX:
                    return {"error": f"Records waiting: a whole number from 0 (off) to {SEND_EARLY_MAX}."}
                changes["sendEarlyAt"] = v
            if isinstance(body.get("credit"), str):
                credit = body["credit"].strip()[:24]
                if credit and not re.fullmatch(r"[\w .'-]+", credit):
                    return {"error": "Letters, numbers, spaces and . ' - only."}
                changes["credit"] = credit
            if body.get("startMode") in startup.MODES:
                try:
                    startup.set_mode(body["startMode"])
                    if body["startMode"] == "wow" and self.start_waiter:
                        self.start_waiter()
                except OSError as e:
                    return {"error": f"Windows wouldn't save that ({e.strerror or e})."}
                changes["startDefaulted"] = True  # (the player's choice: never set again by the app)
            if isinstance(body.get("game"), str):
                g = game.normalize(body["game"])
                if not g:
                    return {"error": "That isn't a WoW Forever folder (it has WTF and Interface)."}
                self.game = g
                changes["game"] = str(g)
            self.config.update(**changes)
            self.refresh()
            return self.state()
        if path == "/api/show":  # (a second start: this one's window shown instead)
            if self.show_window:
                self.show_window()
                return {"ok": True}
            return {"ok": False}
        if path == "/api/send":  # (Send Now: whatever the switch and "Send at most every"; the site's limits still hold)
            self.refresh()
            entry = self.send() if any(self.waiting()) else None
            return {"entry": entry, **self.state()}
        if path == "/api/delete" and isinstance(body.get("id"), str):
            return {"result": self.sender.delete(body["id"]), **self.state()}
        if path == "/api/update-now":  # (the Overview's Update And Relaunch)
            self.update_now()
            return self.state()
        if path == "/api/update":  # (Check for Updates)
            self.update_state = selfupdate.check(self.config, force=True)
            return self.state()
        return {"error": "unknown"}


def make_handler(app: App, token: str, port_ref: list):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj, default=str).encode(), "application/json")

        def _route(self, method: str) -> None:
            if self.headers.get("Host", "") not in (f"127.0.0.1:{port_ref[0]}", f"localhost:{port_ref[0]}"):
                return self._send(403, b"", "text/plain")
            u = urlparse(self.path)
            if u.path.startswith("/api/"):
                if not secrets.compare_digest(self.headers.get("X-Token", ""), token):
                    return self._json({"error": "forbidden"}, 403)
                body = {}
                if method == "POST":
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 100_000:
                        return self._json({"error": "too large"}, 413)
                    try:
                        body = json.loads(self.rfile.read(n) or b"{}")
                    except ValueError:
                        return self._json({"error": "bad request"}, 400)
                    body = body if isinstance(body, dict) else {}
                try:
                    with app.lock:
                        return self._json(app.handle(method, u.path, body))
                except Exception as e:  # noqa: BLE001
                    return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
            if method != "GET":
                return self._send(405, b"", "text/plain")
            name = "index.html" if u.path in ("", "/") else u.path.lstrip("/")
            if not re.fullmatch(r"[A-Za-z0-9_\-]+\.(html|css|js|png|ico|svg)", name):
                return self._send(404, b"", "text/plain")
            f = UI_DIR / name
            if not f.is_file():
                return self._send(404, b"", "text/plain")
            self._send(200, f.read_bytes(), mimetypes.guess_type(name)[0] or "application/octet-stream")

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

    return Handler


def serve(app: App, port: int = 0):
    token = secrets.token_urlsafe(24)
    port_ref = [port]
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, token, port_ref))
    port_ref[0] = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    threading.Thread(target=app.run_scheduler, daemon=True).start()
    threading.Thread(target=app.run_update_checks, daemon=True).start()
    return httpd, f"http://127.0.0.1:{port_ref[0]}/#{token}"
