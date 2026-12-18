"""What the player collected, and sending it (AzerothGPS 1.4.6's data volunteers; AzerothGPS docs/volunteers.md
section 9).

Read: the account's SavedVariables\\AzerothGPS.lua, only its AzerothGPS_Collected (the records, the NPCs' own fields,
the objects, the rares and bosses, the portal links, the route flips, the Report a Problem reports), never while WoW may be writing it (the file unchanged for STEADY seconds).
Sent: the records packed exactly as the addon packs a hand-off and as the website's upload page does, with the reports,
to azerothgps.com/api/collect, each upload as many records as fit in BODY_BUDGET bytes; what was sent is remembered by each record's
key, last-seen time and count, so only new or changed records go again. A failed upload waits RETRY_AFTER seconds,
doubling each time (at most an hour); when the site says to slow down it names its limit and when it clears
("retry_after"), and that wait is used instead. Every upload is logged with its submission id (deletable from the app). Nothing
about the player: no account or character names, the anonymous install id and an opt-in credit name only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION, luaparse

API = os.environ.get("AGPS_COLLECTOR_API") or "https://azerothgps.com"
HEADER = "AGPSC1\n"
HEADER2 = "AGPSC2\n"  # (NPC records and the typed ones: TYPES)
# AzerothGPS 1.4.8: "AGPSC3 <addon version> <locale>" on its own line, from what the addon keeps with its collected data
# ("addon", "locale"); an older addon's data goes as before
HEADER3 = "AGPSC3 {} {}\n"
_VERSION_OK = re.compile(r"^[0-9A-Za-z.\-]{1,20}$")
_LOCALE_OK = re.compile(r"^[A-Za-z]{4}$")
# An upload's JSON body is kept under BODY_BUDGET bytes, filled with as many records as fit (0.1.11; 0.1.10 sent at most
# 400 a time, and the site's 20 uploads a day per connection held a second account's thousands back for days). The site
# takes up to 512 KB (lambda/report.py: COLLECT_MAX) and has no cap on the records: the rest is headroom.
BODY_BUDGET = 384 * 1024
SERVER_MAX = 512 * 1024
REPORTS_MAX = 20  # (the site's check_reports)
STEADY = 10
RETRY_AFTER = 60
LONGEST_WAIT = 2 * 86400  # (a server's retry_after is trusted up to this)
# The site's upload limits (lambda/report.py on the website: COLLECT_PER_HOUR, COLLECT_PER_DAY), for a reply without "max"
DEFAULT_MAX = {"hour": 6, "day": 20}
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
    # AzerothGPS 1.4.8: an NPC's own info, one per NPC (its title, faction, the services its windows showed, its
    # trainer kind, flight node, the quests it offers and takes, the levels seen, its type), and what a vendor sells
    "i": ("npcinfo", "id:n name:s title:s fg:k svc:k tk:k node:n qo:q qt:q lmin:l lmax:l ctype:s first:n last:n n:n"),
    "v": ("vendors", "id:n name:s items:q first:n last:n n:n"),
    # AzerothGPS 1.4.11: a guide's NPC the addon's data misses (a guide step named it, none of that name near the
    # step's point, or only farther off): the guide's point, and its real spot once the player targeted or talked to it
    "g": ("guidenpcs", "kind:k id:n cont:i x:c y:c map:n nx:c ny:c nz:c prec:p first:n last:n n:n name:s guide:k sub:s"),
    # AzerothGPS 1.4.16: a cave's way in (where the player went indoors or out with no way in known near): the spot, the
    # height AzerothGPS believed, the map, the way they went (degrees), "cave" over a known cave (ck: its key's number)
    # or "open", the subzone
    "e": ("caveways", "kind:k cont:i x:c y:c z:c map:n dir:n at:k ck:n first:n last:n n:n sub:s"),
}
LIST_MAX = 160  # ("q": a list of whole numbers, base 36 split by "/")


# An NPC's sighting with its place (AzerothGPS 1.4.6's spots, "!n"): kept in `records` beside an older addon's plain
# ones (its `t` "n"); the game's map id, zone and subzone, AzerothGPS's own floor height and its source (floor, grid,
# ground), indoors or out ("in"/"out"). Packed typed; a plain record as before (pack).
SIGHTING = ("id:n cont:i x:c y:c z:c zsrc:k io:k prec:p map:n react:n level:l first:n last:n n:n name:s zone:s sub:s "
            "fg:k pf:k")  # (fg the NPC's faction, pf the player's: AzerothGPS 1.4.8)
SIGHTING_LEGACY = 17  # (the fields before 1.4.8: types.json's "legacy")


# (the fields a record can't be sent without: an older addon's mailbox, kept before these, has no precision or name)
REQUIRED = {"o": ("kind", "cont", "prec", "first", "last", "n", "name"),
            "u": ("kind", "id", "cont", "prec", "first", "last", "n", "name"),
            "l": ("kind", "c1", "c2", "first", "last", "n"), "f": ("cont", "x", "y", "why", "first", "last", "n"),
            "i": ("id", "name", "first", "last", "n"), "v": ("id", "name", "items", "first", "last", "n"),
            "g": ("kind", "cont", "x", "y", "first", "last", "n", "name"),
            "e": ("kind", "cont", "x", "y", "first", "last", "n")}


def _enc(kind: str, v) -> str:
    if v is None:
        return ""
    if kind == "k":
        return "".join(ch for ch in str(v).lower() if "a" <= ch <= "z")[:12]
    if kind == "s":
        return "".join(" " if ch in ";,\t|" else ch for ch in str(v))[:64]
    if kind == "g":
        return "".join(ch for ch in str(v) if ch.isdigit() or "a" <= ch <= "z" or ch in ":/-")[:160]
    if kind == "q":
        vals = list(v.values()) if isinstance(v, dict) else v if isinstance(v, list) else []
        nums = [x for x in vals if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < 36 ** 6]
        return "/".join(to36(x) for x in nums[:LIST_MAX])
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return ""
    return to36(v * 10) if kind == "c" else to36(v)


def _tags(r: dict) -> list[str]:
    return [t for t in (list(r["tags"].values()) if isinstance(r.get("tags"), dict) else r.get("tags") or [])
            if isinstance(t, str) and t.isalnum() and t == t.lower() and len(t) <= 8][:8]


def pack_typed(t: str, r: dict) -> str:
    """One typed record as the addon's V.PackTyped writes it."""
    spec = SIGHTING if t == "n" else TYPES[t][1]
    fields = spec.split()
    if t == "n" and r.get("fg") is None and r.get("pf") is None:
        fields = fields[:SIGHTING_LEGACY]  # (an older addon's sighting: sent in its own form, as before)
    f = ["!" + t] + [_enc(fd.split(":")[1], r.get(fd.split(":")[0])) for fd in fields]
    tags = _tags(r)
    return ",".join(f) + ("," + "+".join(tags) if tags else "")


def typed_rows(collected: dict) -> list[tuple[str, str, dict]]:
    """(type, key, record) for every typed record kept."""
    out = []
    for t, (tbl, _) in TYPES.items():
        rows = collected.get(tbl)
        items = rows.items() if isinstance(rows, dict) else enumerate(rows or [])
        for k, r in items:
            if isinstance(r, dict) and all(r.get(f) not in (None, [], {}) for f in REQUIRED[t]):
                out.append((t, str(k), r))
    return out


def header(collected: dict, recs: list[dict]) -> str:
    """The upload's first line: AGPSC3 with the addon's version and language when the addon kept them (1.4.8 and up),
    else AGPSC2 (typed records) or AGPSC1, as before."""
    ver, loc = collected.get("addon"), collected.get("locale")
    if isinstance(ver, str) and _VERSION_OK.match(ver) and isinstance(loc, str) and _LOCALE_OK.match(loc):
        return HEADER3.format(ver, loc)
    return HEADER2 if any("_t" in r or r.get("t") == "n" for r in recs) else HEADER


def valid(r: dict) -> bool:
    return all(isinstance(r.get(k), (int, float)) for k in ("id", "cont", "x", "y")) and bool(r.get("name"))


def sent_key(r: dict) -> str:
    return f"{r['id']}:{r['cont']}:{int(r['x'] // 20)}:{int(r['y'] // 20)}:{r.get('level')}"


def sent_mark(r: dict) -> str:
    return f"{r.get('last') or 0}:{r.get('n') or 1}"


def is_sent(t: str | None, k, r: dict, marks: list[dict]) -> bool:
    """Whether a record went already, by any account's marks (`marks`: each account's {key: mark}). 0.1.11: an NPC
    record (t None) went once its key did: seen again (a newer last-seen time or count) it adds nothing, so it isn't
    sent again; a typed record (t its letter, k its key) goes again only when it changed (its mark), and counts as
    sent when any account sent it as it is now or newer (a later last-seen time, or the same and a count as high)."""
    if t is None:
        key = sent_key(r)
        return any(key in m for m in marks)
    key, mark = f"{t}:{k}", sent_mark(r)
    mine = _mark_order(mark)
    for m in marks:
        got = m.get(key)
        if got == mark or (got is not None and mine is not None and (_mark_order(got) or (-1, -1)) >= mine):
            return True
    return False


def _mark_order(mark) -> tuple[float, float] | None:
    """A sent mark ("last:n") as (last, n), to tell newer from older; None when it isn't one."""
    try:
        last, n = str(mark).split(":")
        return float(last), float(n)
    except ValueError:
        return None


def _report(r: dict) -> dict:
    return {"kind": r["kind"], "text": str(r.get("text") or "")[:500], "debug": str(r.get("debug") or "")[:6000],
            "version": str(r.get("version") or "")[:20],
            "at": int(r["at"]) if isinstance(r.get("at"), (int, float)) else None}


def _packed(r: dict) -> str:
    return pack_typed(r["_t"], r) if "_t" in r else pack_typed("n", r) if r.get("t") == "n" else pack(r)


def body_size(body: dict) -> int:
    """The bytes http_post sends for `body`."""
    return len(json.dumps(body).encode("utf-8"))


def batch(collected: dict, recs: list[dict], reps: list[dict], credit: str, install: str,
          budget: int = BODY_BUDGET) -> tuple[list[dict], list[dict], dict]:
    """One upload's records, reports and body: the reports (at most REPORTS_MAX), then as many records, in order, as
    keep the JSON body within `budget` bytes. Each record's size is its packed line as JSON writes it (names
    outside ASCII escaped), so the body's size is exact. At least one record or report always goes."""
    reps = reps[:REPORTS_MAX]
    # (the header first: AGPSC1 and AGPSC2 are the same length, so the records kept never change its size)
    body = {"data": header(collected, recs), "credit": credit or "", "install": install, "app": VERSION,
            "reports": [_report(r) for r in reps]}
    while len(body["reports"]) > 1 and body_size(body) > budget:
        body["reports"].pop()  # (the rest go next time)
    reps = reps[:len(body["reports"])]
    size = body_size(body)
    lines = []
    for r in recs:
        line = _packed(r)
        grow = len(json.dumps(line)) - 2 + (1 if lines else 0)  # (its escaped text, and the ";" before it)
        if size + grow > budget and (lines or reps):
            break
        lines.append(line)
        size += grow
    recs = recs[:len(lines)]
    body["data"] = header(collected, recs) + ";".join(lines)
    return recs, reps, body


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
        # (0.1.10: each account's own marks, by its WTF folder's name; the top-level "records" and "reports" are
        # 0.1.9's one account's, kept as they were and taken as every account's starting marks)
        self.state.setdefault("accounts", {})
        self.retry_at, self.backoff = 0.0, RETRY_AFTER
        self.failed = None  # (the last failed upload's log entry, until one goes: the app's note)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def marks(self, account: str | None = None) -> dict:
        """What was sent from `account`: {"records": {key: mark}, "reports": [key]} (None: the top level, 0.1.9's). An
        account seen first starts from 0.1.9's marks: a record counts as sent only by its key, last-seen time and count,
        so another account's mark never matches by chance, and the account 0.1.9 read sends nothing again."""
        if account is None:
            return self.state
        accts = self.state["accounts"]
        if not isinstance(accts.get(account), dict):
            accts[account] = {"records": dict(self.state["records"]), "reports": list(self.state["reports"])}
        m = accts[account]
        m.setdefault("records", {})
        m.setdefault("reports", [])
        return m

    def all_marks(self) -> list[dict]:
        """Every account's record marks (and 0.1.9's), for is_sent: a record any account sent counts as sent."""
        out = [self.state["records"]]
        out += [m["records"] for m in self.state["accounts"].values()
                if isinstance(m, dict) and isinstance(m.get("records"), dict)]
        return out

    def pending(self, collected: dict, account: str | None = None) -> tuple[list[dict], list[dict]]:
        """The records and reports not sent yet (from `account`; a record counts as sent by any account: is_sent)."""
        sent = self.marks(account)
        marks = self.all_marks()
        recs = [r for r in _rows(collected.get("records")) if valid(r) and not is_sent(None, None, r, marks)]
        recs += [dict(r, _t=t, _k=k) for t, k, r in typed_rows(collected) if not is_sent(t, k, r, marks)]
        done = set(sent["reports"])
        reps = [r for r in _rows(collected.get("reports")) if r.get("kind") and self._report_key(r) not in done]
        return recs, reps

    @staticmethod
    def _report_key(r: dict) -> str:
        return f"{r.get('at')}:{r.get('kind')}:{(r.get('text') or '')[:40]}"

    def upload(self, collected: dict, credit: str, install: str, now: float | None = None, post=None,
               account: str | None = None) -> dict | None:
        """One batch sent from `account`'s data; its log entry, or None (nothing to send, or waiting after a failure:
        the wait is the connection's, so every account's)."""
        now = time.time() if now is None else now
        if now < self.retry_at:
            return None
        sent = self.marks(account)
        recs, reps = self.pending(collected, account)
        if not recs and not reps:
            self.failed = None
            return None
        recs, reps, body = batch(collected, recs, reps, credit, install)
        try:
            res = (post or http_post)("/api/collect", body)
        except OSError as e:
            res = {"ok": False, "code": f"network: {type(e).__name__}"}
        if not res.get("ok"):
            entry = {"at": now, "ok": False, "code": res.get("code") or "error"}
            wait = server_wait(res)
            if wait is None:
                wait, self.backoff = self.backoff, min(self.backoff * 2, 3600)
            if entry["code"] == "slow-down":
                if res.get("limit") in ("hour", "day", "site"):
                    entry["limit"] = res["limit"]
                if isinstance(res.get("max"), int) and not isinstance(res.get("max"), bool) and res["max"] > 0:
                    entry["max"] = res["max"]
            self.retry_at = entry["retry_at"] = now + wait
            self.failed = entry
        else:
            self.retry_at, self.backoff, self.failed = 0.0, RETRY_AFTER, None
            for r in recs:
                sent["records"][f"{r['_t']}:{r['_k']}" if "_t" in r else sent_key(r)] = sent_mark(r)
            sent["reports"] += [self._report_key(r) for r in reps]
            entry = {"at": now, "ok": True, "id": res.get("id"), "records": len(recs), "reports": len(reps)}
        if account is not None:
            entry["account"] = account  # (the app's own log only: never sent)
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


def server_wait(res: dict) -> float | None:
    """The seconds the site asked to wait (its 429's "retry_after"), or None to use the app's own backoff."""
    w = res.get("retry_after")
    if isinstance(w, bool) or not isinstance(w, (int, float)) or not w > 0:
        return None
    return float(min(w, LONGEST_WAIT))


def wait_text(seconds: float) -> str:
    """ "23 min", "5 h", "1 h 30 min"; whole minutes, rounded up."""
    mins = max(1, -(-int(seconds) // 60))
    if mins < 60:
        return f"{mins} min"
    h, m = divmod(mins, 60)
    return f"{h} h" + (f" {m} min" if m else "")


def upload_note(entry: dict | None, now: float | None = None, auto: bool = True) -> dict | None:
    """The note for a failed upload, saying which wait is in effect: {"kind": "warn" (the site's limit: yellow) or
    "error" (anything else: red), "text": ...}; None when the last upload went. `auto`: the app sends by itself (else
    the wait is for Send Now)."""
    if not entry or entry.get("ok"):
        return None
    left = (entry.get("retry_at") or 0) - (time.time() if now is None else now)
    if auto:
        again = f"Trying again in {wait_text(left)}." if left > 0 else "Trying again shortly."
    else:
        again = f"Send Now works again in {wait_text(left)}." if left > 0 else "Send Now can try again."
    if entry.get("code") != "slow-down":
        return {"kind": "error", "text": f"Upload failed ({entry.get('code')}). {again}"}
    limit = entry.get("limit")
    most = entry.get("max") or DEFAULT_MAX.get(limit)
    text = {"hour": f"Upload limit: {most} an hour from your connection.",
            "day": f"Daily upload limit: {most} a day from your connection.",
            "site": "The site's daily upload limit is full."}.get(limit, "Server asked to slow down.")
    return {"kind": "warn", "text": f"{text} {again}"}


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
        header = ((e.headers.get("Retry-After") if e.headers else None) or "").strip()
        if "retry_after" not in res and header.isdigit():
            res["retry_after"] = int(header)
        return res


def overview_all(stores: dict, sender: Sender) -> tuple[dict, list[dict]]:
    """The Overview's totals over every account read ({account: collected}), and each account's line."""
    lines = [dict(overview(c, sender, a), account=a) for a, c in sorted(stores.items())]
    total = overview({}, sender)
    for k in ("npcs", "records", "guards", "objects", "portals", "bosses", "rares", "flips", "reports",
              "pendingRecords", "pendingReports"):
        total[k] = sum(ln[k] for ln in lines)
    return total, lines


def overview(collected: dict, sender: Sender, account: str | None = None) -> dict:
    """The Overview page's cards (for `account`'s data; the uploads are every account's)."""
    recs = [r for r in _rows(collected.get("records")) if valid(r)]
    npcs = {r["id"] for r in recs}
    guards = {r["id"] for r in recs if isinstance(r.get("react"), (int, float)) and r["react"] <= 2}
    objects = _rows(collected.get("objects"))
    notable = _rows(collected.get("notable"))
    links = _rows(collected.get("links"))
    reports = _rows(collected.get("reports"))
    ups = [e for e in sender.state["log"] if e.get("ok") and (account is None or e.get("account") == account)]
    pend_r, pend_p = sender.pending(collected, account)
    return {"npcs": len(npcs), "records": len(recs), "guards": len(guards), "objects": len(objects),
            "portals": sum(1 for o in objects if o.get("kind") == "portal") + len(links),
            "bosses": len({r.get("id") for r in notable if r.get("kind") in ("boss", "kill")}),
            "rares": len({r.get("id") for r in notable if r.get("kind") in ("rare", "rareelite")}),
            "flips": len(_rows(collected.get("flips"))),
            "reports": len(reports), "uploads": len(ups), "sentRecords": sum(e.get("records", 0) for e in ups),
            "pendingRecords": len(pend_r), "pendingReports": len(pend_p),
            "lastUpload": max((e["at"] for e in ups), default=None)}
