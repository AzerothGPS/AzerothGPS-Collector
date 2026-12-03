"""Settings' "Start the app: When WoW Forever starts": a tiny helper (`--wait-for-wow`) started at sign-in by the Run
value (startup.py). Every few seconds it reads Windows' process list for WoW Forever's client (game.wow_pid: by its
program's folder, the game folder set in the app or else a `_forever_` folder, so retail WoW doesn't count; nothing in
the game is read or changed); when the client starts, it starts the app into the tray (a running app stays as
it is: one app per data folder, instance.py), then keeps waiting for the next time. The app stays in the tray when WoW
ends. The helper ends once the Run value no longer says "When WoW Forever starts" (Off, or When Windows starts).

It stays small: no window, no pywebview, no web server; one helper at a time.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from pathlib import Path

from . import game, startup

POLL = 4.0  # seconds between looks
MUTEX = "Local\\AzerothGPSCollector-WaitForWoW"
_mutex = None


def watch(running, start, wanted, sleep=time.sleep, poll: float = POLL, stop=lambda: False) -> int:
    """The helper's loop: start() each time running() turns true (and at once when WoW already runs); end when
    wanted() turns false. Returns how many times it started the app."""
    started, was = 0, False
    while not stop():
        if not wanted():
            break
        now = running()
        if now and not was:
            try:
                start()
                started += 1
            except OSError:
                pass  # (tried again the next time WoW starts)
        was = now
        sleep(poll)
    return started


def game_folder(data_dir: str | None = None) -> str | None:
    """The game folder set in the app (its config.json, read only), or None."""
    from .config import default_dir  # (small: json and paths)
    try:
        path = Path(data_dir) if data_dir else default_dir()
        g = json.loads((path / "config.json").read_text(encoding="utf-8-sig")).get("game")
        return g if isinstance(g, str) and g else None
    except (OSError, ValueError, AttributeError):
        return None


def claim() -> bool:
    """True when this is the only helper (per Windows sign-in)."""
    global _mutex
    if os.name != "nt":
        return True
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    _mutex = k.CreateMutexW(None, False, MUTEX)
    return ctypes.get_last_error() != 183  # (ERROR_ALREADY_EXISTS)


def start_app(extra: list[str] | None = None) -> None:
    """The app, into the tray, on its own (it outlives this helper)."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([*startup.program(), "--tray", *(extra or [])], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def spawn() -> None:
    """The helper now, not only at the next sign-in (just installed or updated, or just chosen in Settings). A helper
    already running stays the only one: the new one ends at once."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([*startup.program(), startup.FLAGS["wow"]], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv: list[str]) -> int:
    extra, data_dir = [], None
    if "--data-dir" in argv and argv.index("--data-dir") + 1 < len(argv):
        data_dir = argv[argv.index("--data-dir") + 1]
        extra = ["--data-dir", data_dir]
    if not claim():
        return 0
    watch(lambda: game.wow_pid(game_folder(data_dir)) is not None, lambda: start_app(extra),
          lambda: startup.mode() == "wow")
    return 0
