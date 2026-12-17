"""Telling AzerothGPS what the app uploaded (AzerothGPS 1.4.10): after each upload that went, the app writes
`Interface\\AddOns\\AzerothGPS\\CollectorSeen.lua` in each WoW Forever folder it knows that has AzerothGPS:

    AzerothGPS_CollectorApp = { lastUpload = <unix time>, through = <unix time>, store = "<id>" }

AzerothGPS ships that file as an empty stub and reads it when it loads (at login or a /reload): it doesn't remind a
Collector to upload within 3 days of `lastUpload`, and it lets go of the records the app has sent. `through`: every
collected record last seen by then went in an upload as it is now (any record not sent yet, or changed since it was,
keeps `through` before it); `store`: the random id AzerothGPS keeps with its collected data (`sid`), so another
account on the same game knows the upload wasn't its data. Only that one file is written, through a temporary file and
a rename in the same folder; never the saved files (WTF). A folder that can't be written is skipped and logged.

0.1.10 (2026-12-16: a second game account switched 0.1.9 to that account, and this file named its store, so
the play account's reminder came back): the app uploads every account, and the one file has each one's store:

    AzerothGPS_CollectorApp = { lastUpload = ..., through = ..., store = "<id>",
                                stores = { ["<id>"] = { lastUpload = ..., through = ... }, ... } }

The top-level fields are the account uploaded last, for AzerothGPS before 1.4.14 (which reads only those); AzerothGPS
1.4.14 and up read their own store's entry. The stores are kept in the app's folder (stores.json), STORES_KEPT at most.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import collect

FILE = "CollectorSeen.lua"
LOG = "seen.log"
LOG_LINES = 100
STORES = "stores.json"
STORES_KEPT = 20  # (the newest uploads' stores; a game rarely has more than a few accounts)
# (the collected data's tables AzerothGPS sweeps, by the record type each is sent as: None for the NPC records)
TABLES = {"records": None, **{tbl: t for t, (tbl, _) in collect.TYPES.items()}}
_SID_OK = re.compile(r"^[0-9A-Za-z_-]{1,40}$")


def _stamp(r: dict) -> float | None:
    """When a record was last seen, as AzerothGPS reads it (its `last`, else its `first`)."""
    for k in ("last", "first"):
        v = r.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return v
    return None


def _items(v):
    if isinstance(v, dict):
        return v.items()
    if isinstance(v, list):
        return enumerate(v)
    return []


def through(collected: dict, sent) -> int | None:
    """The newest time T where every record last seen by T was sent (collect.is_sent: an NPC record once its key went,
    a typed one as it is now), or None (nothing sent). `sent`: the Sender's record marks, one account's {key: mark} or
    a list of every account's (Sender.all_marks). Never past a record that wasn't sent, can't be sent, or changed since
    it was."""
    marks = [sent] if isinstance(sent, dict) else list(sent)
    newest_sent, oldest_unsent = None, None
    for tbl, t in TABLES.items():
        for k, r in _items(collected.get(tbl)):
            if not isinstance(r, dict):
                continue
            stamp = _stamp(r)
            if stamp is None:
                continue  # (AzerothGPS gives it a date of its own, after this)
            if t is None:
                done = collect.valid(r) and collect.is_sent(None, k, r, marks)
            else:
                done = (all(r.get(f) not in (None, [], {}) for f in collect.REQUIRED[t])
                        and collect.is_sent(t, k, r, marks))
            if done:
                newest_sent = stamp if newest_sent is None else max(newest_sent, stamp)
            else:
                oldest_unsent = stamp if oldest_unsent is None else min(oldest_unsent, stamp)
    if newest_sent is None:
        return None
    best = newest_sent if oldest_unsent is None else min(newest_sent, oldest_unsent - 1)
    best = int(best // 1)
    return best if best > 0 else None


def store_id(collected: dict) -> str | None:
    """AzerothGPS's id for its collected data (`sid`, AzerothGPS 1.4.10), or None."""
    sid = collected.get("sid")
    return sid if isinstance(sid, str) and _SID_OK.match(sid) else None


def _entry(last_upload, through_at) -> list[str]:
    fields = [f"lastUpload = {int(last_upload)}"]
    if through_at:
        fields.append(f"through = {int(through_at)}")
    return fields


def content(last_upload: float, through_at: int | None, store: str | None, stores: dict | None = None) -> str:
    """The file's text. `stores`: {sid: {"lastUpload", "through"}}, every account's (after the top-level fields, so
    AzerothGPS's install-addon reads a lastUpload before any "}")."""
    fields = _entry(last_upload, through_at)
    if store:
        fields.append(f'store = "{store}"')
    rows = [f'["{sid}"] = {{ {", ".join(_entry(e["lastUpload"], e.get("through")))} }}'
            for sid, e in sorted((stores or {}).items()) if _SID_OK.match(sid)]
    if rows:
        fields.append(f"stores = {{ {', '.join(rows)} }}")
    return ("-- Written by the AzerothGPS Collector app after each upload (AzerothGPS reads it at login).\n"
            f"AzerothGPS_CollectorApp = {{ {', '.join(fields)} }}\n")


def addon_folders(games) -> list[Path]:
    """Each game folder's AzerothGPS addon folder, where it's installed (its toc there), once each."""
    out, seen = [], set()
    for g in games:
        if not g:
            continue
        folder = Path(g) / "Interface" / "AddOns" / "AzerothGPS"
        try:
            key = os.path.normcase(str(folder.resolve()))
            if key in seen or not (folder / "AzerothGPS.toc").is_file():
                continue
        except OSError:
            continue
        seen.add(key)
        out.append(folder)
    return out


def write(folder: Path, text: str) -> None:
    """The file written whole: a temporary file in the same folder, then renamed over it."""
    target = Path(folder) / FILE
    tmp = Path(folder) / f".{FILE}.{os.getpid()}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def log(app_folder: Path | None, line: str) -> None:
    """A line in the app's seen.log (its last LOG_LINES kept); never raises."""
    if not app_folder:
        return
    try:
        p = Path(app_folder) / LOG
        old = p.read_text(encoding="utf-8").splitlines() if p.is_file() else []
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join((old + [f"{stamp} {line}"])[-LOG_LINES:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def load_stores(app_folder: Path | None) -> dict:
    """The stores the app has uploaded ({sid: {"lastUpload", "through"}}), from its folder; {} when none or unreadable."""
    if not app_folder:
        return {}
    try:
        got = json.loads((Path(app_folder) / STORES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for sid, e in (got.items() if isinstance(got, dict) else []):
        if isinstance(sid, str) and _SID_OK.match(sid) and isinstance(e, dict) and _num(e.get("lastUpload")):
            out[sid] = {"lastUpload": int(e["lastUpload"])}
            if _num(e.get("through")):
                out[sid]["through"] = int(e["through"])
    return out


def save_stores(app_folder: Path | None, stores: dict) -> None:
    if not app_folder:
        return
    try:
        p = Path(app_folder) / STORES
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(stores, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except OSError as e:
        log(app_folder, f"couldn't save {STORES}: {type(e).__name__}: {e}")


def tell_addon(games, collected: dict, sent, uploaded_at: float, app_folder: Path | None = None) -> list[Path]:
    """After an upload that went: CollectorSeen.lua written in each game's AzerothGPS folder, this upload's account
    at the top level and every account's store in `stores`. The folders written."""
    through_at, store = through(collected, sent), store_id(collected)
    stores = load_stores(app_folder)
    if store:
        stores[store] = {"lastUpload": int(uploaded_at), **({"through": int(through_at)} if through_at else {})}
        stores = dict(sorted(stores.items(), key=lambda kv: -kv[1]["lastUpload"])[:STORES_KEPT])
        save_stores(app_folder, stores)
    text = content(uploaded_at, through_at, store, stores)
    done = []
    for folder in addon_folders(games):
        try:
            write(folder, text)
            done.append(folder)
        except OSError as e:
            log(app_folder, f"couldn't write {folder / FILE}: {type(e).__name__}: {e}")
    return done
