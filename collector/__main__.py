"""Start the app: `python -m collector [--game PATH] [--data-dir DIR] [--no-window] [--tray]`.

The window is pywebview when it's installed (Edge WebView2 in the app's own window), else Microsoft Edge in app mode,
else the default browser. At launch it checks for an update (selfupdate.py) when auto-update is on.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from . import APP_NAME, instance, selfupdate, window
from .config import Config
from .server import App, serve
from .window import HEIGHT, WIDTH

EDGE_FLAGS = ["--no-first-run", "--no-default-browser-check", "--disable-default-apps", "--disable-extensions",
              "--disable-sync", "--disable-features=Translate,msImplicitSignin,msEdgeSyncSignin,msSignInPromo"]


def edge_path() -> str | None:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.isfile(p):
            return p
    return shutil.which("msedge")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="collector", description=APP_NAME)
    ap.add_argument("--game", help="the WoW Forever folder (..._forever_); else the saved one, else found")
    ap.add_argument("--data-dir", help="the app's own folder (settings, what's been sent)")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-window", action="store_true", help="just serve, and print the window's address")
    ap.add_argument("--browser", action="store_true", help="the default browser, not an app window")
    ap.add_argument("--tray", action="store_true", help="start in the tray, no window (Windows startup)")
    args = ap.parse_args(argv)

    config = Config(Path(args.data_dir) if args.data_dir else None)
    if not args.no_window and not instance.claim(config.folder):
        if not args.tray:
            instance.wake(config.folder)
        return 0
    app = App(config, args.game)
    if config["autoUpdate"]:  # (on launch: a newer version staged and swapped in before the window opens)
        st = selfupdate.check(config)
        app.update_state = st
        if st.get("state") == "ready" and selfupdate.apply(Path(st["path"]), config.folder):
            return 0
    httpd, url = serve(app, args.port)
    instance.remember(config.folder, url)
    print(f"{APP_NAME}: {url.split('#')[0]}", flush=True)
    try:
        if args.no_window:
            print(url, flush=True)
            while True:
                time.sleep(3600)

        def ready(hooks):
            app.show_window = hooks.show

        if not args.browser and window.run(url, config, hidden=args.tray, on_ready=ready):
            return 0
        if (edge := edge_path()) and not args.browser:
            proc = subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={(config.folder / 'edge').resolve()}",
                                     f"--window-size={WIDTH},{HEIGHT}", *EDGE_FLAGS])
            proc.wait()
        else:
            webbrowser.open(url)
            print("Close this window to quit.", flush=True)
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        app.stop.set()
        httpd.shutdown()
        instance.forget(config.folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
