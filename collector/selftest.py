"""`--self-test FILE`: the built app checks it has everything it needs, with no window and no dialog, and writes
{"ok", "version", "missing"} to FILE (a windowed .exe has no console). tools/build_exe.py runs it on every build, so a
release can't ship with a part left out (a module that didn't compile, say). Exit code 0 when all is there.
"""

from __future__ import annotations

import importlib
import json
import sys
import traceback

# Every module of the app (tests/test_collect.py checks this list against the collector folder), and what the window
# needs.
MODULES = ("collect", "config", "game", "instance", "luaparse", "procs", "seen", "selfupdate", "server", "startup",
           "selftest", "waiter", "window", "winframe", "__main__")
WINDOW = ("webview", "webview.platforms.winforms")


def check() -> dict:
    missing = []
    for name in [f"collector.{m}" for m in MODULES] + list(WINDOW):
        try:
            importlib.import_module(name)
        except BaseException:  # noqa: BLE001 - written down, never a dialog
            missing.append({"module": name, "error": traceback.format_exc(limit=3)})
    from . import VERSION
    from .server import UI_DIR
    for f in ("index.html", "app.js", "app.ico"):
        if not (UI_DIR / f).is_file():
            missing.append({"module": f"ui/{f}", "error": "not there"})
    return {"ok": not missing, "version": VERSION, "missing": missing}


def main(argv: list[str]) -> int:
    out = argv[argv.index("--self-test") + 1] if argv.index("--self-test") + 1 < len(argv) else None
    try:
        result = check()
    except BaseException:  # noqa: BLE001
        result = {"ok": False, "version": None, "missing": [{"module": "?", "error": traceback.format_exc()}]}
    text = json.dumps(result, indent=1)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
    elif sys.stdout:
        print(text)
    return 0 if result["ok"] else 1
