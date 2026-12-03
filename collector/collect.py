"""What the player collected, and sending it (AzerothGPS 1.4.6's data volunteers; AzerothGPS docs/volunteers.md
section 9).

Read: the account's SavedVariables\\AzerothGPS.lua, only its AzerothGPS_Collected (the records, the NPCs' own fields,
the objects, the rares and bosses, the portal links, the route flips, the Report a Problem reports), never while WoW may be writing it (the file unchanged for STEADY seconds).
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
HEADER2 = "AGPSC2\n"  # (NPC records and the typed ones: TYPES)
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


# The typed records (AzerothGPS 1.4.6's data volunteers, uploads headed AGPSC2): objects (crafting stations,
# mailboxes, meeting stones, portals, barber chairs, guild vaults...), NPCs worth their own line (rares, bosses,
# librarians, barbers...), links (a portal or a dungeon's
# door, from where to where) and route flips (a route that turned back on a player following it). Packed as the
# addon's VolunteersComm.lua V.PackTyped and the website's upload page: "!" and the type's letter, then the fields
# (k a word, n/i a whole number, c a coordinate or height in tenths of a yard, p a precision, l a level, s a name,
# g a route's first legs), then the tags.
TYPES = {
    "o": ("objects", "kind:k oid:n cont:i x:c y:c z:c prec:p map:n first:n last:n n:n name:s sub:s"),
    "u": ("notable", "kind:k id:n cont:i x:c y:c z:c prec:p map:n level:l cls:k ex:n first:n last:n n:n name:s sub:s"),
    "l": ("links", "kind:k c1:i x1:c y1:c z1:c m1:n c2:i x2:c y2:c z2:c m2:n first:n last:n n:n name:s"),
    "f": ("flips", "cont:i x:c y:c z:c map:n zb:c za:c dc:i dx:c dy:c dz:c why:k first:n last:n n:n legs:g sub:s"),
}


# An NPC's sighting with its place (AzerothGPS 1.4.6's spots, "!n"): kept in `records` beside an older addon's plain
# ones (its `t` "n"); the game's map id, zone and subzone, AzerothGPS's own floor height and its source (floor, grid,
# ground), indoors or out ("in"/"out"). Packed typed; a plain record as before (pack).
SIGHTING = "id:n cont:i x:c y:c z:c zsrc:k io:k prec:p map:n react:n level:l first:n last:n n:n name:s zone:s sub:s"


# (the fields a record can't be sent without: an older addon's mailbox, kept before these, has no precision or name)
REQUIRED = {"o": ("kind", "cont", "prec", "first", "last", "n", "name"),
            "u": ("kind", "id", "cont", "prec", "first", "last", "n", "name"),
            "l": ("kind", "c1", "c2", "first", "last", "n"), "f": ("cont", "x", "y", "why", "first", "last", "n")}


def _enc(kind: str, v) -> str:
    if v is None:
        return ""
    if kind == "k":
        return "".join(ch for ch in str(v).lower() if "a" <= ch <= "z")[:12]
    if kind == "s":
        return "".join(" " if ch in ";,\t|" else ch for ch in str(v))[:64]
    if kind == "g":
        return "".join(ch for ch in str(v) if ch.isdigit() or "a" <= ch <= "z" or ch in ":/-")[:160]
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return ""
    return to36(v * 10) if kind == "c" else to36(v)


def _tags(r: dict) -> list[str]:
    return [t for t in (list(r["tags"].values()) if isinstance(r.get("tags"), dict) else r.get("tags") or [])
            if isinstance(t, str) and t.isalnum() and t == t.lower() and len(t) <= 8][:8]


def pack_typed(t: str, r: dict) -> str:
    """One typed record as the addon's V.PackTyped writes it."""
    spec = SIGHTING if t == "n" else TYPES[t][1]
    f = ["!" + t] + [_enc(fd.split(":")[1], r.get(fd.split(":")[0])) for fd in spec.split()]
    tags = _tags(r)
    return ",".join(f) + ("," + "+".join(tags) if tags else "")


def typed_rows(collected: dict) -> list[tuple[str, str, dict]]:
    """(type, key, record) for every typed record kept."""
    out = []
    for t, (tbl, _) in TYPES.items():
        rows = collected.get(tbl)
        items = rows.items() if isinstance(rows, dict) else enumerate(rows or [])
        for k, r in items:
            if isinstance(r, dict) and all(r.get(f) is not None for f in REQUIRED[t]):
                out.append((t, str(k), r))
    return out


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
        recs += [dict(r, _t=t, _k=k) for t, k, r in typed_rows(collected)
                 if self.state["records"].get(f"{t}:{k}") != sent_mark(r)]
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
        head = HEADER2 if any("_t" in r or r.get("t") == "n" for r in recs) else HEADER
        packed = ";".join(pack_typed(r["_t"], r) if "_t" in r else pack_typed("n", r) if r.get("t") == "n" else pack(r)
                          for r in recs)
        body = {"data": head + packed, "credit": credit or "", "install": install,
                "reports": [{"kind": r["kind"], "text": str(r.get("text") or "")[:500],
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
                self.state["records"][f"{r['_t']}:{r['_k']}" if "_t" in r else sent_key(r)] = sent_mark(r)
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
    notable = _rows(collected.get("notable"))
    links = _rows(collected.get("links"))
    reports = _rows(collected.get("reports"))
    ups = [e for e in sender.state["log"] if e.get("ok")]
    pend_r, pend_p = sender.pending(collected)
    return {"npcs": len(npcs), "records": len(recs), "guards": len(guards), "objects": len(objects),
            "portals": sum(1 for o in objects if o.get("kind") == "portal") + len(links),
            "bosses": len({r.get("id") for r in notable if r.get("kind") in ("boss", "kill")}),
            "rares": len({r.get("id") for r in notable if r.get("kind") in ("rare", "rareelite")}),
            "flips": len(_rows(collected.get("flips"))),
            "reports": len(reports), "uploads": len(ups), "sentRecords": sum(e.get("records", 0) for e in ups),
            "pendingRecords": len(pend_r), "pendingReports": len(pend_p),
            "lastUpload": max((e["at"] for e in ups), default=None)}
