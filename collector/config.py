"""The app's own settings and folder (never in the game folder)."""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path

DEFAULTS = {
    "game": None,  # the client folder (...\World of Warcraft\_forever_)
    "account": None,  # (0.1.9 and before: the one account read; 0.1.10 reads every account, so this is unused)
    "autoUpload": True,  # "Send my collected data automatically": on by default (installing the app is the opt-in)
    "autoUploadV2": True,  # set once the on-by-default change has been applied to an older config
    "paused": False,  # the pause switch
    "credit": "",  # the name to thank on the website (opt-in, editable, cleared on request)
    "install": None,  # an anonymous id made at first start (random; never anything about the player or the PC)
    "autoUpdate": True,  # self-update on launch (selfupdate.py), on by default
    "updateLatest": "",  # the newest release the last update check saw (the Overview's "Update available")
    "window": None,  # the window's last {width, height, x, y, maximized}
    "trayNoted": False,
    "closeToTray": True,
    "startDefaulted": False,  # set once "Start the app" got its default (When WoW Forever starts): startup.py
    # 0.1.13: "Send at most every": "now" (Right away, as before), "15m", "1h" or "exit" (When I close the game);
    # and "or sooner when this many records are waiting" (0: off). A config without them gets these (server.py).
    "sendEvery": "15m",
    "sendEarlyAt": 300,
}


def _stored_has(path: Path, key: str) -> bool:
    try:
        stored = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return True  # unreadable: leave it alone
    return isinstance(stored, dict) and key in stored


def default_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "AzerothGPS Collector"


class Config:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder) if folder else default_dir()
        self.path = self.folder / "config.json"
        self.values = dict(DEFAULTS)
        self.lock = threading.RLock()  # (the window, the sender and the local API all save: one at a time)
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8-sig"))  # (a BOM too: Notepad, PowerShell)
            if isinstance(stored, dict):
                self.values.update(stored)
        except (OSError, ValueError):
            pass
        if self.path.exists() and not _stored_has(self.path, "autoUploadV2"):
            # Configs saved before sending was on by default kept autoUpload false without anyone choosing it.
            self.values["autoUpload"] = True
            self.values["autoUploadV2"] = True
            self.save()
        if not self.values.get("install"):
            self.values["install"] = secrets.token_hex(16)
            self.save()

    def __getitem__(self, key):
        return self.values.get(key, DEFAULTS.get(key))

    def update(self, **kw) -> None:
        with self.lock:
            self.values.update(kw)
            self.save()

    def save(self) -> None:
        """Written whole, then swapped in. One save at a time (two threads sharing the .tmp made one fail with
        PermissionError: the window's close then ended the app instead of going to the tray), and a swap Windows
        refuses for a moment (an antivirus or the search indexer reading the file) is tried again."""
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.values, indent=1), encoding="utf-8")
            for attempt in range(10):
                try:
                    os.replace(tmp, self.path)
                    return
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.05)
