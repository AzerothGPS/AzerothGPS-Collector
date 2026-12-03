"""One app at a time per data folder: with the app in the tray, opening it again shows that one's window instead of
starting a second (two would both send the same records).

A named mutex says one is running; the running one leaves its address in `<data dir>/instance.json` (its port and
token, the folder being the player's own), and a second start asks it to show its window (`/api/show`), then ends.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import urllib.request
from pathlib import Path

_mutex = None
FILE = "instance.json"


def claim(folder: Path) -> bool:
    """True when this is the only app on this data folder (it keeps the claim until it ends)."""
    global _mutex
    if os.name != "nt":
        return True
    name = "Local\\AzerothGPSCollector-" + hashlib.sha1(str(Path(folder).resolve()).lower().encode()).hexdigest()[:16]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    _mutex = k.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183  # (ERROR_ALREADY_EXISTS)


def remember(folder: Path, url: str) -> None:
    port, token = url.split("//", 1)[1].split("/", 1)[0].split(":")[1], url.split("#", 1)[1]
    p = Path(folder) / FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"port": int(port), "token": token}), encoding="utf-8")


def forget(folder: Path) -> None:
    try:
        (Path(folder) / FILE).unlink()
    except OSError:
        pass


def wake(folder: Path) -> bool:
    """Ask the app already running on this folder to show its window. False when it can't be reached."""
    try:
        d = json.loads((Path(folder) / FILE).read_text(encoding="utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{int(d['port'])}/api/show", data=b"{}", method="POST",
                                     headers={"X-Token": str(d["token"]), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r).get("ok") is True
    except (OSError, ValueError, KeyError):
        return False
