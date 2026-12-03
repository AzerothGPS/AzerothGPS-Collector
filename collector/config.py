"""The app's own settings and folder (never in the game folder)."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

DEFAULTS = {
    "game": None,  # the client folder (...\World of Warcraft\_forever_)
    "account": None,  # the WTF account folder read (the first one with collected data when unset)
    "autoUpload": True,  # "Send my collected data automatically": on by default (installing the app is the opt-in)
    "autoUploadV2": True,  # set once the on-by-default change has been applied to an older config
    "paused": False,  # the pause switch
    "credit": "",  # the name to thank on the website (opt-in, editable, cleared on request)
    "install": None,  # an anonymous id made at first start (random; never anything about the player or the PC)
    "autoUpdate": True,  # self-update on launch (selfupdate.py), on by default
    "window": None,  # the window's last {width, height, x, y, maximized}
    "trayNoted": False,
    "closeToTray": True,
}


def _stored_has(path: Path, key: str) -> bool:
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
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
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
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
        self.values.update(kw)
        self.save()

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.values, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
