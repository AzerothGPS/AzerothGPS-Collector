"""The WoW Forever folder: finding it, its accounts, the AzerothGPS addons' saved files, and whether WoW runs.

The game folder is the client's own folder (`...\\World of Warcraft\\_forever_`), the one with `WTF` and
`Interface`. Nothing here writes to it (seen.py writes AzerothGPS's CollectorSeen.lua, and only that).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

GAME_EXE = "Wow.exe"  # WoW Forever's client (in _forever_)
GAME_EXES = (GAME_EXE, "WowB.exe")  # (and the beta client's, where a tester has it)


def game_exes() -> tuple[str, ...]:
    """The client's file names (AGPS_COLLECTOR_WOW_EXE stands in another program for tests: never the real game)."""
    test = os.environ.get("AGPS_COLLECTOR_WOW_EXE")
    return (test,) if test else GAME_EXES
PRODUCT_FOLDER = "_forever_"
# (the live client's folder first; the beta's too, where a tester has it)
PRODUCT_FOLDERS = ("_forever_", "_classic_beta_")
ADDON_PREFIX = "AzerothGPS"

# The addons the app knows by name (others starting with AzerothGPS are shown as they are).
KNOWN_ADDONS = {
    "AzerothGPS": "AzerothGPS",
    "AzerothGPS_StreetView": "StreetView",
}

COMMON_ROOTS = [
    r"C:\Program Files (x86)\World of Warcraft",
    r"C:\Program Files\World of Warcraft",
    r"D:\World of Warcraft",
    r"D:\Games\World of Warcraft",
    r"E:\World of Warcraft",
    r"E:\Games\World of Warcraft",
]


def is_game_dir(path: str | Path | None) -> bool:
    """A client folder: it has WTF or Interface\\AddOns (the exe isn't required, so a copy works too)."""
    if not path:
        return False
    p = Path(path)
    return p.is_dir() and ((p / "WTF").is_dir() or (p / "Interface" / "AddOns").is_dir())


def normalize(path: str | Path) -> Path | None:
    """The client folder from what the player picked: the folder itself, World of Warcraft above it, or the exe."""
    p = Path(str(path).strip().strip('"'))
    if p.is_file():
        p = p.parent
    for cand in (p, *(p / f for f in PRODUCT_FOLDERS)):
        if is_game_dir(cand):
            return cand
    return None


def _battlenet_roots() -> list[str]:
    """Install folders named in the Battle.net agent's product database (read as bytes, never parsed further)."""
    db = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Battle.net" / "Agent" / "product.db"
    try:
        data = db.read_bytes()
    except OSError:
        return []
    found = []
    for m in re.finditer(rb"[A-Za-z]:[\\/][^\x00-\x1f\"*?<>|]{2,200}?World of Warcraft", data):
        s = m.group().decode("utf-8", "replace").replace("/", "\\")
        if s not in found:
            found.append(s)
    return found


def find_game_dirs() -> list[Path]:
    """Every WoW Forever client folder found on this PC, the likeliest first."""
    out: list[Path] = []
    for root in _battlenet_roots() + COMMON_ROOTS:
        for folder in PRODUCT_FOLDERS:
            p = normalize(Path(root) / folder)
            if p and p not in out:
                out.append(p)
    return out


def wow_pid(game_dir: str | Path | None = None) -> int | None:
    """WoW Forever's client's process id while it runs, else None: the process list read from Windows, and each
    client's program path (is_forever_client: retail's isn't counted); nothing in the process is read or changed.
    `game_dir`: the game folder set in the app, if any. A new id means WoW was restarted."""
    if os.environ.get("AGPS_COLLECTOR_FAKE_WOW") is not None:  # (tests and previews)
        if os.environ["AGPS_COLLECTOR_FAKE_WOW"] != "1":
            return None
        return int(os.environ.get("AGPS_COLLECTOR_FAKE_WOW_PID") or 4242)
    if os.name != "nt":
        return None
    from . import procs
    for exe in game_exes():
        for pid in procs.find_all(exe):
            if is_forever_client(procs.image_path(pid), game_dir):
                return pid
    return None


def is_forever_client(exe_path: str | None, game_dir: str | Path | None = None) -> bool:
    """Whether a running client is WoW Forever's, by where its program is: inside the game folder set in the app, or
    (none set) in a `_forever_` folder, as in the default install. Retail's and Classic's clients share its file name
    but live in their own folders (`_retail_`, `_classic_`), so they never count. A path Windows won't give: not counted."""
    if not exe_path:
        return False
    folder = [p.lower() for p in PureWindowsPath(exe_path).parent.parts]
    if game_dir:
        root = [p.lower() for p in PureWindowsPath(str(game_dir).rstrip("\\/")).parts]
        return folder[:len(root)] == root
    return PRODUCT_FOLDER in folder


def wow_running(game_dir: str | Path | None = None) -> bool:
    """Whether WoW Forever's client is running."""
    return wow_pid(game_dir) is not None


@dataclass
class SavedFile:
    """One addon's saved data file."""
    path: Path
    rel: str  # relative to the game folder, with forward slashes
    addon: str  # the file's name without .lua: the addon that writes it
    account: str
    character: str | None = None  # "<realm folder>/<character folder>" for a per-character file
    size: int = 0
    mtime: float = 0.0

    @property
    def label(self) -> str:
        return KNOWN_ADDONS.get(self.addon, self.addon)


@dataclass
class Game:
    root: Path
    accounts: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.accounts = self.find_accounts()

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def find_accounts(self) -> list[str]:
        base = self.root / "WTF" / "Account"
        if not base.is_dir():
            return []
        return sorted(d.name for d in base.iterdir()
                      if d.is_dir() and d.name != "SavedVariables" and (d / "SavedVariables").is_dir())

    def saved_files(self, account: str | None = None) -> list[SavedFile]:
        """The AzerothGPS addons' saved files: account-wide, then per character."""
        out = []
        for acct in ([account] if account else self.accounts):
            base = self.root / "WTF" / "Account" / acct
            for p in sorted((base / "SavedVariables").glob(f"{ADDON_PREFIX}*.lua")):
                out.append(self._file(p, acct, None))
            for p in sorted(base.glob(f"*/*/SavedVariables/{ADDON_PREFIX}*.lua")):
                ch = p.parent.parent.relative_to(base).as_posix()
                out.append(self._file(p, acct, ch))
        return out

    def _file(self, p: Path, acct: str, ch: str | None) -> SavedFile:
        st = p.stat()
        return SavedFile(p, self.rel(p), p.stem, acct, ch, st.st_size, st.st_mtime)

    def addons(self) -> dict[str, str | None]:
        """The installed AzerothGPS addons and their versions (the toc's ## Version)."""
        out = {}
        base = self.root / "Interface" / "AddOns"
        if not base.is_dir():
            return out
        for d in sorted(base.iterdir()):
            if d.is_dir() and d.name.startswith(ADDON_PREFIX):
                toc = d / f"{d.name}.toc"
                out[d.name] = toc_field(toc, "Version") if toc.is_file() else None
        return out

    def game_build(self) -> str | None:
        """The client's version, "1.60.1.70009", from the launcher's .build.info beside the folder."""
        info = self.root.parent / ".build.info"
        try:
            lines = info.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return None
        if not lines:
            return None
        cols = [c.split("!")[0] for c in lines[0].split("|")]
        for line in lines[1:]:
            row = dict(zip(cols, line.split("|")))
            if row.get("Product") == "wow_classic_beta" and row.get("Version"):
                return row["Version"]
        return None


def toc_field(toc: Path, name: str) -> str | None:
    try:
        for line in toc.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            m = re.match(r"##\s*" + re.escape(name) + r"\s*:\s*(.+)", line)
            if m:
                return m.group(1).strip()
    except OSError:
        pass
    return None
