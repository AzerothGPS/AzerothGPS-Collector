"""Starting the app by itself: Settings' "Start the app": Off, When WoW starts, When Windows starts.

One value in the player's own Run key (HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run: per user, nothing
machine-wide, no admin; it shows in Task Manager's Startup apps), or none:
- When WoW starts: `--wait-for-wow`, the app's tiny helper (waiter.py) that waits at sign-in and starts the app into
  the tray when WoW Forever's client starts (Windows has no clean "when a program starts" hook without changing system
  settings, which the app doesn't do);
- When Windows starts: `--tray`, the app itself, in the tray;
- Off: the value deleted.
The value is the source of truth (the helper reads it to know when to stop). Only for the app on the player's own WoW
folder (not the sandbox preview). The .exe is used once it's built.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

TEST_KEY = os.environ.get("AGPS_COLLECTOR_RUN_KEY")  # (tests and sandbox runs: a key of their own)
RUN_KEY = TEST_KEY or r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "AzerothGPS Collector"
LAUNCHER = Path(__file__).resolve().parents[1] / "AzerothGPS Collector.pyw"
BUILT = Path(__file__).resolve().parents[1] / "dist" / "AzerothGPS Collector" / "AzerothGPS Collector.exe"
MODES = ("off", "wow", "windows")
FLAGS = {"wow": "--wait-for-wow", "windows": "--tray"}


def program() -> list[str]:
    """What runs the app: the .exe (the running one, or the one built beside this source), else pythonw with the
    launcher (no console)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    if BUILT.is_file():
        return [str(BUILT)]
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return [str(pyw if pyw.is_file() else exe), str(LAUNCHER)]


def command(mode: str = "windows") -> str:
    return " ".join(f'"{p}"' for p in program()) + " " + FLAGS[mode]


def _key(write: bool, key: str):
    import winreg
    return winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0,
                              winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE if write else winreg.KEY_QUERY_VALUE)


def entry(key: str | None = None) -> str | None:
    try:
        import winreg
        with _key(False, key or RUN_KEY) as k:
            return winreg.QueryValueEx(k, NAME)[0]
    except OSError:
        return None


def mode(key: str | None = None) -> str:
    """What the entry says: "wow", "windows" or "off"."""
    v = entry(key)
    if not v:
        return "off"
    return "wow" if FLAGS["wow"] in v else "windows"


def enabled(key: str | None = None) -> bool:
    return mode(key) != "off"


def set_mode(m: str, key: str | None = None) -> None:
    if m not in MODES:
        raise ValueError(m)
    import winreg
    with _key(True, key or RUN_KEY) as k:
        if m == "off":
            try:
                winreg.DeleteValue(k, NAME)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command(m))


def set_enabled(on: bool, key: str | None = None) -> None:
    """(When Windows starts, or off: the first version's switch.)"""
    set_mode("windows" if on else "off", key)


def refresh(key: str | None = None) -> bool:
    """When it's on, the entry pointed at what runs the app now (the .exe once it's built). True if it changed."""
    m = mode(key)
    if m == "off" or entry(key) == command(m):
        return False
    set_mode(m, key)
    return True
