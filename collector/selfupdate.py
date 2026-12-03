"""Self-update on launch.

At start (and once a day while running): the public repo's latest GitHub release (the API, no sign-in, nothing about
the player sent: one request with the app's name as its user agent, the answer cached a day). A newer version than
this one: its zip and its SHA256SUMS downloaded into the app's folder, the zip's SHA-256 checked against the sums
(the app isn't code-signed: the checksum is the check), unpacked beside the running app; then a small updater (a .cmd, since a
running .exe can't replace itself) waits for the app to quit, moves the running folder aside as the previous version,
moves the new one in and starts it; if the new one doesn't start, the previous version comes back. "Check for
Updates" and the auto-update switch (on by default) in Settings.

The releases come from github.com/AzerothGPS/AzerothGPS-Collector (AGPS_COLLECTOR_REPO stands in another repo for
tests; set blank, no check at all).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import APP_NAME, VERSION

DEFAULT_REPO = "AzerothGPS/AzerothGPS-Collector"
REPO = os.environ.get("AGPS_COLLECTOR_REPO", DEFAULT_REPO).strip()
EVERY = 24 * 3600
MAX_ZIP = 300 * 1024 * 1024
ASSET = re.compile(r"^AzerothGPS[-_ ]Collector[-_ ]v?(\d+(?:\.\d+)*)\.zip$", re.I)


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def _get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME.replace(' ', '-')}/{VERSION}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too big")
    return data


def latest(get=_get) -> dict | None:
    """The newest release newer than this app: {version, zip, sums}, or None."""
    if not REPO:
        return None
    try:
        raw = get(f"https://api.github.com/repos/{REPO}/releases/latest", 512 * 1024)
    except urllib.error.HTTPError as e:
        if e.code == 404:  # no release published yet: nothing newer than this app
            return None
        raise
    rel = json.loads(raw)
    version = str(rel.get("tag_name") or "").lstrip("v")
    if vtuple(version) <= vtuple(VERSION):
        return None
    zip_url = sums_url = None
    for a in rel.get("assets") or []:
        name, url = a.get("name") or "", a.get("browser_download_url") or ""
        if ASSET.match(name):
            zip_url = url
        elif name.upper() == "SHA256SUMS":
            sums_url = url
    if not (zip_url and sums_url):
        return None
    return {"version": version, "zip": zip_url, "sums": sums_url}


def verify(blob: bytes, sums: str, name: str) -> bool:
    """The zip's SHA-256 is the one SHA256SUMS lists for its name."""
    digest = hashlib.sha256(blob).hexdigest()
    for line in sums.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower() == digest
    return False


def stage(rel: dict, folder: Path, get=_get) -> Path | None:
    """The new version downloaded, checked and unpacked into <folder>/update/<version>; None when it fails a check."""
    name = rel["zip"].rsplit("/", 1)[-1]
    blob = get(rel["zip"], MAX_ZIP)
    sums = get(rel["sums"], 64 * 1024).decode("utf-8", "replace")
    if not verify(blob, sums, name):
        return None
    out = Path(folder) / "update" / rel["version"]
    out.mkdir(parents=True, exist_ok=True)
    zpath = out.with_suffix(".zip")
    zpath.write_bytes(blob)
    with zipfile.ZipFile(zpath) as z:
        for m in z.namelist():  # (nothing outside its own folder)
            if m.startswith(("/", "\\")) or ".." in Path(m).parts:
                return None
        z.extractall(out)
    zpath.unlink(missing_ok=True)
    return out


UPDATER = r"""@echo off
rem AzerothGPS Collector's updater: wait for the app to quit, swap in the new version, start it; roll back if it fails.
set APP=%~1
set NEW=%~2
set EXE=%~3
:wait
tasklist /FI "PID eq %~4" 2>NUL | find "%~4" >NUL && (timeout /t 1 /nobreak >NUL & goto wait)
if exist "%APP%.previous" rmdir /s /q "%APP%.previous"
move "%APP%" "%APP%.previous" >NUL || goto fail
move "%NEW%" "%APP%" >NUL || (move "%APP%.previous" "%APP%" >NUL & goto fail)
start "" "%APP%\%EXE%"
timeout /t 15 /nobreak >NUL
tasklist /FI "IMAGENAME eq %EXE%" 2>NUL | find /I "%EXE%" >NUL && exit /b 0
rmdir /s /q "%APP%"
move "%APP%.previous" "%APP%" >NUL
start "" "%APP%\%EXE%"
:fail
exit /b 1
"""


def apply(staged: Path, folder: Path) -> bool:
    """Run the updater for the built app (frozen .exe only; from source, nothing to swap). True when it's started:
    the app should quit now."""
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return False
    app_dir = Path(sys.executable).parent
    inner = next((p for p in staged.iterdir() if p.is_dir() and (p / Path(sys.executable).name).is_file()), staged)
    cmd = Path(folder) / "update" / "updater.cmd"
    cmd.write_text(UPDATER, encoding="ascii")
    subprocess.Popen(["cmd", "/c", str(cmd), str(app_dir), str(inner), Path(sys.executable).name, str(os.getpid())],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
    return True


def check(config, force: bool = False, get=_get) -> dict:
    """The check at launch / Check for Updates: {state, version?}. Staged and applied when auto-update is on."""
    if not REPO:
        return {"state": "off", "why": "update checks are switched off"}
    last = config["updateCheckedAt"] or 0
    if not force and time.time() - last < EVERY:
        return {"state": "recent"}
    try:
        rel = latest(get)
    except urllib.error.HTTPError as e:
        return {"state": "failed", "why": f"GitHub answered {e.code}"}
    except (OSError, ValueError) as e:
        return {"state": "failed", "why": "no connection" if isinstance(e, OSError) else type(e).__name__}
    config.update(updateCheckedAt=time.time())
    if not rel:
        return {"state": "current"}
    if not (config["autoUpdate"] or force):
        return {"state": "available", "version": rel["version"]}
    staged = stage(rel, config.folder, get)
    if not staged:
        return {"state": "failed", "why": "the download didn't match its checksum"}
    return {"state": "ready", "version": rel["version"], "path": str(staged)}
