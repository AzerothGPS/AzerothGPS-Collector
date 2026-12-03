"""What the player collected, and sending it (AzerothGPS 1.4.6's NPC data volunteers; AzerothGPS docs/volunteers.md
section 9).

Read: the account's SavedVariables\\AzerothGPS.lua, only its AzerothGPS_Collected (the records, the NPCs' own fields,
the objects, the Report a Problem reports), never while WoW may be writing it (the file unchanged for STEADY seconds).
Sent: the records packed exactly as the addon packs a hand-off and as the website's upload page does, with the reports,
to azerothgps.com/api/collect, in batches of at most BATCH records; what was sent is remembered by each record's
key, last-seen time and count, so only new or changed records go again. A failed upload waits RETRY_AFTER seconds,
doubling each time (at most an hour). Every upload is logged with its submission id (deletable from the app). Nothing
about the player: no account or character names, the anonymous install id and an opt-in credit name only.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION, luaparse

API = os.environ.get("AGPS_COLLECTOR_API") or "https://azerothgps.com"
HEADER = "AGPSC1\n"
BATCH = 400
STEADY = 10
RETRY_AFTER = 60
TIMEOUT = 20


def saved_file(game: Path, account: str) -> Path:
    return Path(game) / "WTF" / "Account" / account / "SavedVariables" / "AzerothGPS.lua"


def accounts(game: Path | None) -> list[str]:
    """The game's accounts that have an AzerothGPS saved file."""
    root = Path(game) / "WTF" / "Account" if game else None
    if not root or not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if (p / "SavedVariables" / "AzerothGPS.lua").is_file())


def steady(path: Path, now: float | None = None) -> bool:
    """Not written in the last STEADY seconds (WoW writes it at logout and /reload)."""
    try:
        return (now or time.time()) - path.stat().st_mtime >= STEADY
    except OSError:
        return False


def read(path: Path) -> dict:
    """AzerothGPS_Collected as a dict ({} when there's none): only that part of the file is kept."""
    data = luaparse.load_savedvariables(path)
    got = data.get("AzerothGPS_Collected")
    return got if isinstance(got, dict) else {}


def _rows(v) -> list:
    if isinstance(v, dict):
        return [x for x in v.values() if isinstance(x, dict)]
    return [x for x in (v or []) if isinstance(x, dict)]


def to36(n) -> str:
    n = int(n // 1) if n >= 0 else -int((-n) // 1 + (1 if (-n) % 1 else 0))
    neg = n < 0
    n = abs(n)
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    s = ""
    while True:
        s = digits[n % 36] + s
        n //= 36
        if n == 0:
            break
    return ("-" if neg else "") + s


def pack(r: dict) -> str:
    """One record as the addon's V.Pack writes it."""
    name = "".join(" " if ch in ";,\t|" else ch for ch in str(r.get("name") or ""))[:64]
    f = [to36(r["id"]), to36(r["cont"]), to36(r["x"] * 10), to36(r["y"] * 10),
         to36(r["z"] * 10) if r.get("z") is not None else "", to36(r.get("prec") or 40),
         to36(r["react"]) if r.get("react") is not None else "", to36(r["level"]) if r.get("level") is not None else "",
         to36(r.get("first") or 0), to36(r.get("last") or 0), to36(r.get("n") or 1), name]
    tags = [t for t in (list(r["tags"].values()) if isinstance(r.get("tags"), dict) else r.get("tags") or [])
            if isinstance(t, str) and t.isalnum() and t == t.lower() and len(t) <= 8][:8]
    return ",".join(f) + ("," + "+".join(tags) if tags else "")


def valid(r: dict) -> bool:
    return all(isinstance(r.get(k), (int, float)) for k in ("id", "cont", "x", "y")) and bool(r.get("name"))


def sent_key(r: dict) -> str:
    return f"{r['id']}:{r['cont']}:{int(r['x'] // 20)}:{int(r['y'] // 20)}:{r.get('level')}"


def sent_mark(r: dict) -> str:
    return f"{r.get('last') or 0}:{r.get('n') or 1}"


class Sender:
    """What's been sent and the upload log, kept in the app's folder (sent.json)."""

    def __init__(self, folder: Path):
        self.path = Path(folder) / "sent.json"
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}
        self.state.setdefault("records", {})
        self.state.setdefault("reports", [])
        self.state.setdefault("log", [])
        self.retry_at, self.backoff = 0.0, RETRY_AFTER

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def pending(self, collected: dict) -> tuple[list[dict], list[dict]]:
        """The records and reports not sent yet."""
        recs = [r for r in _rows(collected.get("records")) if valid(r)
                and self.state["records"].get(sent_key(r)) != sent_mark(r)]
        done = set(self.state["reports"])
        reps = [r for r in _rows(collected.get("reports")) if r.get("kind") and self._report_key(r) not in done]
        return recs, reps

    @staticmethod
    def _report_key(r: dict) -> str:
        return f"{r.get('at')}:{r.get('kind')}:{(r.get('text') or '')[:40]}"

    def upload(self, collected: dict, credit: str, install: str, now: float | None = None, post=None) -> dict | None:
        """One batch sent; its log entry, or None (nothing to send, or waiting after a failure)."""
        now = now or time.time()
        if now < self.retry_at:
            return None
        recs, reps = self.pending(collected)
        if not recs and not reps:
            return None
        recs, reps = recs[:BATCH], reps[:20]
        body = {"data": HEADER + ";".join(pack(r) for r in recs), "credit": credit or "", "install": install,
                "reports": [{"kind": r["kind"], "text": str(r.get("text") or "")[:200],
                             "debug": str(r.get("debug") or "")[:6000], "version": str(r.get("version") or "")[:20],
                             "at": int(r["at"]) if isinstance(r.get("at"), (int, float)) else None} for r in reps]}
        try:
            res = (post or http_post)("/api/collect", body)
        except OSError as e:
            res = {"ok": False, "code": f"network: {type(e).__name__}"}
        if not res.get("ok"):
            self.retry_at, self.backoff = now + self.backoff, min(self.backoff * 2, 3600)
            entry = {"at": now, "ok": False, "code": res.get("code") or "error"}
        else:
            self.retry_at, self.backoff = 0.0, RETRY_AFTER
            for r in recs:
                self.state["records"][sent_key(r)] = sent_mark(r)
            self.state["reports"] += [self._report_key(r) for r in reps]
            entry = {"at": now, "ok": True, "id": res.get("id"), "records": len(recs), "reports": len(reps)}
        self.state["log"] = (self.state["log"] + [entry])[-200:]
        self.save()
        return entry

    def delete(self, sub: str, post=None) -> dict:
        res = (post or http_post)("/api/collect-delete", {"id": sub})
        if res.get("ok"):
            for e in self.state["log"]:
                if e.get("id") == sub:
                    e["deleted"] = True
            self.save()
        return res


def http_post(path: str, body: dict) -> dict:
    data = json.dumps(body).encode("utf-8")
    # The site's /api/* goes through CloudFront to a signed function URL: a POST must carry its body's SHA-256.
    req = urllib.request.Request(API + path, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "x-amz-content-sha256": hashlib.sha256(data).hexdigest(),
                                          "User-Agent": f"AzerothGPS-Collector/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read(64 * 1024) or b"{}")
    except urllib.error.HTTPError as e:
        try:
            res = json.loads(e.read(64 * 1024) or b"{}")
        except ValueError:
            res = {}
        if not isinstance(res, dict) or "code" not in res:
            res = {"ok": False, "code": f"http {e.code}"}
        return res


def overview(collected: dict, sender: Sender) -> dict:
    """The Overview page's cards."""
    recs = [r for r in _rows(collected.get("records")) if valid(r)]
    npcs = {r["id"] for r in recs}
    guards = {r["id"] for r in recs if isinstance(r.get("react"), (int, float)) and r["react"] <= 2}
    objects = _rows(collected.get("objects"))
    reports = _rows(collected.get("reports"))
    ups = [e for e in sender.state["log"] if e.get("ok")]
    pend_r, pend_p = sender.pending(collected)
    return {"npcs": len(npcs), "records": len(recs), "guards": len(guards), "objects": len(objects),
            "reports": len(reports), "uploads": len(ups), "sentRecords": sum(e.get("records", 0) for e in ups),
            "pendingRecords": len(pend_r), "pendingReports": len(pend_p),
            "lastUpload": max((e["at"] for e in ups), default=None)}
