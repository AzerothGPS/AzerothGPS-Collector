"""Start the app: `python -m collector [--game PATH] [--data-dir DIR] [--no-window] [--tray]`.

The window is pywebview when it's installed (Edge WebView2 in the app's own window), else Microsoft Edge in app mode,
else the default browser. At launch, and every few hours while running, it checks for an update (selfupdate.py): installed by itself when
auto-update is on, else shown on the Overview with Update And Relaunch.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import APP_NAME, instance, selfupdate, startup, window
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


def start_default(config: Config, key: str | None = None) -> bool:
    """Once per install: "Start the app" set to When WoW Forever starts, unless it already has a mode (a value in the
    Run key: the player's own choice is kept). Later the player's choice in Settings is the only thing that changes it.
    True when it set the default."""
    if config["startDefaulted"]:
        return False
    done = False
    if startup.entry(key) is None:
        startup.set_mode("wow", key)
        done = True
    config.update(startDefaulted=True)
    return done


def own_start(args) -> bool:
    """The app on the player's own settings, as installed: it may set what starts it with Windows (a run from source,
    or on another data folder, leaves the Run key alone; tests use their own key: AGPS_COLLECTOR_RUN_KEY)."""
    return os.name == "nt" and (bool(startup.TEST_KEY) or (getattr(sys, "frozen", False) and not args.data_dir))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--wait-for-wow" in argv:  # (the small helper: waiter.py)
        from . import waiter
        return waiter.main(argv)
    if "--self-test" in argv:
        from . import selftest
        return selftest.main(argv)
    ap = argparse.ArgumentParser(prog="collector", description=APP_NAME)
    ap.add_argument("--game", help="the WoW Forever folder (..._forever_); else the saved one, else found")
    ap.add_argument("--data-dir", help="the app's own folder (settings, what's been sent)")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-window", action="store_true", help="just serve, and print the window's address")
    ap.add_argument("--browser", action="store_true", help="the default browser, not an app window")
    ap.add_argument("--tray", action="store_true", help="start in the tray, no window (Windows startup)")
    ap.add_argument("--wait-for-wow", action="store_true", help="wait for WoW Forever, then start in the tray")
    ap.add_argument("--self-test", metavar="FILE", help="check the app has all its parts; the result to FILE")
    args = ap.parse_args(argv)

    config = Config(Path(args.data_dir) if args.data_dir else None)
    if not args.no_window and not instance.claim(config.folder):
        if not args.tray:
            instance.wake(config.folder)
        return 0
    app = App(config, args.game)
    selfupdate.heal_uninstall_entry()  # (Apps & features shows this version)
    if own_start(args):
        try:
            start_default(config)
            startup.refresh()  # (the value points at this copy of the app)
            if startup.mode() == "wow":
                from . import waiter
                waiter.spawn()
                app.start_waiter = waiter.spawn
        except OSError:
            pass
    if config["autoUpdate"]:  # (on launch: a newer version staged and swapped in before the window opens)
        st = selfupdate.check(config)
        app.update_state = st
        if st.get("state") == "ready" and selfupdate.apply(Path(st["path"]), config.folder):
            return 0
    else:  # (only looked for: the Overview says so, and its Update And Relaunch installs it)
        threading.Thread(target=app.check_updates, daemon=True).start()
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
            app.quit_app = hooks.quit
            app.has_tray = hooks.has_tray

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
