"""Self-update: at launch, every few hours while running, and the Overview's Update And Relaunch.

At start and while running (at most every EVERY seconds): the public repo's latest GitHub release (the API, no
sign-in, nothing about the player sent: one request with the app's name as its user agent). The newest version seen is
kept ("updateLatest"), so the Overview can say an update is available between checks. A newer version than
this one: its zip and its SHA256SUMS downloaded into the app's folder, the zip's SHA-256 checked against the sums
(the app isn't code-signed: the checksum is the check), unpacked beside the running app; then a small updater (a .cmd, since a
running .exe can't replace itself) waits for the app to quit, moves the running folder aside as the previous version,
moves the new one in and starts it; if the new one doesn't start, the previous version comes back. "Check for
Updates" and the auto-update switch (on by default) in Settings; with the switch off a newer version is only shown
(the Overview's badge), and its Update And Relaunch button downloads, checks and runs it the same way (prepare).

Installed with the Setup exe (an uninstaller, unins000.exe, beside the app): the release's Setup exe instead, checked
against the same SHA256SUMS and run silently (/VERYSILENT ... /RELAUNCH=1). It closes the app, installs over it and
starts it again, and the uninstaller and the version in Apps & features stay right (swapping the folder would leave the
uninstaller behind in the previous one). A version staged by Check for Updates is used at the next start.

The releases come from github.com/AzerothGPS/AzerothGPS-Collector (AGPS_COLLECTOR_REPO stands in another repo for
tests; set blank, no check at all).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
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
EVERY = 3 * 3600
MAX_ZIP = 300 * 1024 * 1024
ASSET = re.compile(r"^AzerothGPS[-_ ]Collector[-_ ]v?(\d+(?:\.\d+)*)\.zip$", re.I)
SETUP = re.compile(r"^AzerothGPS[-_ ]Collector[-_ ]Setup[-_ ]v?(\d+(?:\.\d+)*)\.exe$", re.I)
SETUP_ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/relaunch=1"]
DONE = ".staged"  # (written last: a staged version is only used when it's all there)
APPLYING = "applying.json"  # (a Setup exe started: a second start within SETUP_WAIT doesn't start another)
SETUP_WAIT = 180
APP_ID = "{EFD46257-53C0-4679-BE8B-2B76DDCD3CD9}"  # (tools/installer.iss's AppId)
UNINSTALL_KEY = os.environ.get("AGPS_COLLECTOR_UNINSTALL_KEY") or \
    rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}_is1"


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def _get(url: str, limit: int, progress=None) -> bytes:
    """`progress(done, total)` as it comes in (total: the size the server gave, or 0)."""
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME.replace(' ', '-')}/{VERSION}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        if progress is None:
            data = r.read(limit + 1)
        else:
            total = int(r.headers.get("Content-Length") or 0)
            parts, done = [], 0
            while done <= limit:
                part = r.read(256 * 1024)
                if not part:
                    break
                parts.append(part)
                done += len(part)
                progress(done, total)
            data = b"".join(parts)
    if len(data) > limit:
        raise ValueError("too big")
    return data


def latest(get=_get) -> dict | None:
    """The newest release newer than this app: {version, zip, sums, setup (None when the release has none)}, or None."""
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
    zip_url = sums_url = setup_url = None
    for a in rel.get("assets") or []:
        name, url = a.get("name") or "", a.get("browser_download_url") or ""
        if ASSET.match(name):
            zip_url = url
        elif SETUP.match(name):
            setup_url = url
        elif name.upper() == "SHA256SUMS":
            sums_url = url
    if not (zip_url and sums_url):
        return None
    return {"version": version, "zip": zip_url, "sums": sums_url, "setup": setup_url}


def app_dir() -> Path:
    return Path(sys.executable).parent


def installed(folder: Path | None = None) -> bool:
    """The app was installed by the Setup exe: its uninstaller is beside it (a zip copy has none; from source, no)."""
    if folder is None and not getattr(sys, "frozen", False):
        return False
    return any(Path(folder or app_dir()).glob("unins*.exe"))


def verify(blob: bytes, sums: str, name: str) -> bool:
    """The zip's SHA-256 is the one SHA256SUMS lists for its name."""
    digest = hashlib.sha256(blob).hexdigest()
    for line in sums.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower() == digest
    return False


def stage(rel: dict, folder: Path, get=_get, setup: bool = False) -> Path | None:
    """The new version downloaded, checked and unpacked into <folder>/update/<version> (setup: its Setup exe saved
    there instead); None when it fails a check."""
    url = rel["setup"] if setup else rel["zip"]
    name = url.rsplit("/", 1)[-1]
    blob = get(url, MAX_ZIP)
    sums = get(rel["sums"], 64 * 1024).decode("utf-8", "replace")
    if not verify(blob, sums, name):
        return None
    out = Path(folder) / "update" / rel["version"]
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    if setup:
        (out / name).write_bytes(blob)
        (out / DONE).write_text(name, encoding="ascii")
        return out
    zpath = out.with_suffix(".zip")
    zpath.write_bytes(blob)
    with zipfile.ZipFile(zpath) as z:
        for m in z.namelist():  # (nothing outside its own folder)
            if m.startswith(("/", "\\")) or ".." in Path(m).parts:
                return None
        z.extractall(out)
    zpath.unlink(missing_ok=True)
    (out / DONE).write_text(name, encoding="ascii")
    return out


def pending(folder: Path, setup: bool | None = None) -> Path | None:
    """A version newer than this one, staged whole by an earlier check (Check for Updates: "restart the app"), of the
    kind this copy uses (a Setup exe when installed, else an unpacked zip); the newest one, or None."""
    setup = installed() if setup is None else setup
    best = None
    for d in (Path(folder) / "update").glob("*"):
        if not d.is_dir():
            continue
        if vtuple(d.name) <= vtuple(VERSION):  # (this version or older: already in use, or left behind)
            shutil.rmtree(d, ignore_errors=True)
            continue
        if not (d / DONE).is_file():
            continue
        if bool(_setup_exe(d)) != setup:
            continue
        if best is None or vtuple(d.name) > vtuple(best.name):
            best = d
    return best


def _setup_exe(staged: Path) -> Path | None:
    return next((p for p in Path(staged).glob("*.exe") if SETUP.match(p.name)), None)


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
    """Run the update for the built app (frozen .exe only; from source, nothing to swap): the staged Setup exe
    (installed copies), else the updater. True when it's started: the app should quit now."""
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return False
    setup = _setup_exe(staged)
    if setup:
        if setup_running(folder):  # (started a moment ago, by a start before this one: it starts the app itself)
            return True
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(setup), *SETUP_ARGS], creationflags=flags, close_fds=True)
        mark_setup(folder, staged.name)
        return True
    inner = next((p for p in staged.iterdir() if p.is_dir() and (p / Path(sys.executable).name).is_file()), staged)
    cmd = Path(folder) / "update" / "updater.cmd"
    cmd.write_text(UPDATER, encoding="ascii")
    subprocess.Popen(["cmd", "/c", str(cmd), str(app_dir()), str(inner), Path(sys.executable).name, str(os.getpid())],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
    return True


def mark_setup(folder: Path, version: str, now: float | None = None) -> None:
    p = Path(folder) / "update" / APPLYING
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": version, "at": time.time() if now is None else now}), encoding="utf-8")


def setup_running(folder: Path, now: float | None = None) -> bool:
    """A Setup exe was started for an update less than SETUP_WAIT ago (it closes the app, installs, starts it again)."""
    try:
        d = json.loads((Path(folder) / "update" / APPLYING).read_text(encoding="utf-8"))
        return 0 <= (time.time() if now is None else now) - float(d["at"]) < SETUP_WAIT
    except (OSError, ValueError, KeyError, TypeError):
        return False


def heal_uninstall_entry(folder: Path | None = None, key: str | None = None) -> bool:
    """An installed copy's entry in Apps & features says this version. Setup writes it; a copy updated some other way
    (an older updater's folder swap, by hand) keeps the old number. Only the player's own HKCU entry, only
    DisplayVersion, and only when the entry is there. True when it was changed."""
    if os.name != "nt" or not installed(folder):
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key or UNINSTALL_KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
            try:
                shown = winreg.QueryValueEx(k, "DisplayVersion")[0]
            except FileNotFoundError:
                shown = None
            if shown == VERSION:
                return False
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
            return True
    except OSError:
        return False


def check(config, force: bool = False, get=_get) -> dict:
    """The check at launch / Check for Updates: {state, version?}. Staged and applied when auto-update is on."""
    if not REPO:
        return {"state": "off", "why": "update checks are switched off"}
    last = config["updateCheckedAt"] or 0
    if not force and time.time() - last < EVERY:
        staged = pending(config.folder)
        if staged:
            return {"state": "ready", "version": staged.name, "path": str(staged)}
        seen = str(config["updateLatest"] or "")
        if seen and vtuple(seen) > vtuple(VERSION):  # (found by an earlier check, not installed yet)
            return {"state": "available", "version": seen}
        return {"state": "recent"}
    try:
        rel = latest(get)
    except urllib.error.HTTPError as e:
        return {"state": "failed", "why": f"GitHub answered {e.code}"}
    except (OSError, ValueError) as e:
        return {"state": "failed", "why": "no connection" if isinstance(e, OSError) else type(e).__name__}
    config.update(updateCheckedAt=time.time(), updateLatest=rel["version"] if rel else "")
    if not rel:
        return {"state": "current"}
    setup = installed()
    if not (config["autoUpdate"] or force) or (setup and not rel["setup"]):
        return {"state": "available", "version": rel["version"]}  # (installed, and the release has no Setup exe)
    staged = stage(rel, config.folder, get, setup=setup)
    if not staged:
        return {"state": "failed", "why": "the download didn't match its checksum"}
    return {"state": "ready", "version": rel["version"], "path": str(staged)}


def prepare(config, get=_get) -> dict:
    """Update And Relaunch: the newer version downloaded and checked against SHA256SUMS (as check does), or the one
    already staged. {state: "ready" (with path), "failed" (with why), "current", or "available" (it can't be used:
    an installed copy and a release without a Setup exe)}."""
    staged = pending(config.folder)
    if staged:
        return {"state": "ready", "version": staged.name, "path": str(staged)}
    return check(config, force=True, get=get)
