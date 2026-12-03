"""The app's own window: pywebview when it's installed, a native window showing the UI on WebView2 (no
browser, profile or extensions), borderless (winframe.py). It opens where it was last. Closing it leaves the app in
the tray, still running, so collecting keeps going; the tray's Quit ends it. Without pywebview,
__main__ opens Edge in app mode instead (closing that quits).
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

from . import APP_NAME, winframe
from .config import Config

WIDTH, HEIGHT = 1000, 680
MIN_W, MIN_H = 900, 600
ICON = Path(__file__).parent / "ui" / "app.ico"
BACKGROUND = "#0a0b0d"  # (shown before the page paints: the page's own background)
APP_ID = "AzerothGPS.Collector"  # (its own taskbar button and icon, not Python's)


def virtual_screen() -> tuple[int, int, int, int] | None:
    """The box around every screen: x, y, width, height (None off Windows)."""
    if os.name != "nt":
        return None
    m = ctypes.windll.user32.GetSystemMetrics
    return m(76), m(77), m(78), m(79)  # (SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN)


def geometry(saved, screen: tuple[int, int, int, int] | None) -> dict:
    """Where the window opens: its last size (at least the minimum) and place, unless that's off the screens now (a
    screen unplugged): then centered."""
    g = {"width": WIDTH, "height": HEIGHT, "x": None, "y": None}
    if not isinstance(saved, dict):
        return g
    try:
        g["width"], g["height"] = max(MIN_W, int(saved["width"])), max(MIN_H, int(saved["height"]))
    except (KeyError, TypeError, ValueError):
        return g
    x, y = saved.get("x"), saved.get("y")
    if isinstance(x, int) and isinstance(y, int) and screen:
        sx, sy, sw, sh = screen
        if sx <= x + 120 <= sx + sw and sy <= y + 15 <= sy + sh - 40:  # (enough of its title bar to grab)
            g["x"], g["y"] = x, y
    return g


def _enable_title_bar_regions() -> bool:
    """WebView2's non-client regions on: the page's `app-region: drag` title bar is the window's caption (dragging,
    snapping, double-click to maximize, Windows' own). Set as pywebview's WebView2 gets ready, before the page loads.
    False when this pywebview or WebView2 can't (the window keeps its standard frame then)."""
    try:
        from webview.platforms import edgechromium  # type: ignore
        from Microsoft.Web.WebView2.Core import CoreWebView2Settings  # type: ignore  # (loaded with it)
        if not hasattr(CoreWebView2Settings, "IsNonClientRegionSupportEnabled"):
            return False
    except Exception:
        return False
    ready = edgechromium.EdgeChrome.on_webview_ready
    if getattr(ready, "_agps", False):
        return True

    def on_webview_ready(self, sender, args):
        if args.IsSuccess:
            try:
                sender.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True
            except Exception:
                pass
        return ready(self, sender, args)

    on_webview_ready._agps = True
    edgechromium.EdgeChrome.on_webview_ready = on_webview_ready
    return True


class Hooks:
    """What the rest of the app may do to the window, from any thread."""

    def __init__(self, show, quit, visible, has_tray=lambda: False):
        self.show, self.quit, self.visible, self.has_tray = show, quit, visible, has_tray


def to_tray(close_to_tray: bool, quitting: bool, ending: bool) -> bool:
    """Whether the window's X (or Alt+F4, the taskbar's Close) hides it to the tray rather than ending the app: always,
    unless the tray's Quit asked, Windows is signing out, or the player turned "Close to the system tray" off. Nothing
    else counts: not an update waiting (it's used at the next start), not a failed save or a tray icon not made yet."""
    return bool(close_to_tray) and not quitting and not ending


def guarded(what: str, fn, problem) -> bool:
    """fn() run so that a failure is written down (problem(what)) and never ends the app. True when it ran."""
    try:
        fn()
        return True
    except Exception:  # noqa: BLE001 - a detail of the window never ends collecting
        problem(what)
        return False


def run(url: str, config: Config, hidden: bool = False, on_ready=None) -> bool:
    """The app in its own window, and its tray icon, until the tray's Quit (or Windows signing out; or the window's X
    with "Close to the system tray" off: `to_tray`). `hidden`: start in the tray only (the icon is made then too).
    `on_ready(Hooks)`: showing it, quitting, whether it's shown, from any thread (a second start brings this one up). False when pywebview isn't installed or can't open a window."""
    try:
        import webview  # type: ignore
    except ImportError:
        return False
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    g = geometry(config["window"], virtual_screen())
    saved = config["window"] if isinstance(config["window"], dict) else {}
    state = dict(g, maximized=bool(saved.get("maximized")))
    frameless = os.name == "nt" and _enable_title_bar_regions()
    controls = winframe.Controls() if frameless else None
    win = webview.create_window(APP_NAME, url, width=g["width"], height=g["height"], x=g["x"], y=g["y"],
                                min_size=(MIN_W, MIN_H), background_color=BACKGROUND, frameless=frameless,
                                easy_drag=False, js_api=controls, maximized=state["maximized"], hidden=hidden)
    tray: dict = {}  # (the icon, once made)

    def problem(what: str) -> None:  # (written down where the player's settings are: window.log)
        import traceback
        try:
            with open(Path(config.folder) / "window.log", "a", encoding="utf-8") as f:
                f.write(f"{what}:\n{traceback.format_exc()}\n")
        except OSError:
            pass
    quitting = {"on": False}

    # (handlers take *args: the size or place comes last, whatever else pywebview passes first. The normal size and
    # place are kept: not a maximized or minimized one)
    def normal() -> bool:
        return not (controls and controls._frame and (controls._frame.maximized()
                                                      or controls._frame.u.IsIconic(controls._frame.hwnd)))

    def resized(*a):
        if len(a) >= 2 and normal():
            state.update(width=int(a[-2]), height=int(a[-1]))

    def moved(*a):
        if len(a) >= 2 and normal() and int(a[-2]) > -30000:
            state.update(x=int(a[-2]), y=int(a[-1]))

    def save():
        if controls and controls._frame:
            state["maximized"] = controls._frame.maximized()
        config.update(window={k: state[k] for k in ("width", "height", "x", "y", "maximized")})

    def show_now():  # (on the window's thread)
        form = win.native
        form.Show()
        if controls and controls._frame and controls._frame.u.IsIconic(controls._frame.hwnd):
            controls._frame.command(winframe.SC_RESTORE)
        form.Activate()

    def show():  # (from any thread)
        if win.native is not None:
            from System import Action  # type: ignore
            win.native.Invoke(Action(show_now))

    def quit_app():  # (the tray's Quit, on the window's thread)
        quitting["on"] = True
        win.destroy()

    def make_tray():  # (on the window's thread; once)
        if "icon" not in tray:
            tray["icon"] = winframe.Tray(ICON, show_now, quit_app)

    def closing(*a):  # (on the window's thread: False keeps it open)
        guarded("saving the window's place", save, problem)
        if to_tray(config["closeToTray"], quitting["on"], winframe.ENDING.is_set()):
            if "icon" not in tray:  # (not made yet, or it failed: try again now, it's the way back)
                guarded("the tray icon", make_tray, problem)
            if "icon" in tray:
                win.native.Hide()
                if not config["trayNoted"]:
                    def note():
                        tray["icon"].note(APP_NAME + " is still running", "It's in the tray, by the clock, so it keeps "
                                          "sending what you collect. Right-click the icon to quit.")
                        config.update(trayNoted=True)
                    guarded("the tray note", note, problem)
                return False
            def minimize():  # (no tray to go to: minimized to the taskbar, still running)
                from System.Windows.Forms import FormWindowState  # type: ignore
                win.native.WindowState = FormWindowState.Minimized
            guarded("minimizing", minimize, problem)
            return False
        if "icon" in tray:
            guarded("removing the tray icon", tray["icon"].remove, problem)
            tray.clear()
        return True

    def shown(*a):  # (the frame and the tray icon, on the window's own thread)
        if os.name != "nt":
            return
        from System import Action  # type: ignore
        form = win.native

        def setup():
            if frameless and controls._frame is None:
                guarded("the window's frame", lambda: setattr(controls, "_frame",
                                                              winframe.Frame(form, (g["width"], g["height"]))), problem)
            guarded("the tray icon", make_tray, problem)
        form.Invoke(Action(setup))

    def loaded(*a):  # (a window started hidden, in the tray, is never shown: its icon is made once the page loads)
        if os.name != "nt" or win.native is None or "icon" in tray:
            return
        from System import Action  # type: ignore
        win.native.Invoke(Action(lambda: guarded("the tray icon", make_tray, problem)))

    win.events.resized += resized
    win.events.moved += moved
    win.events.closing += closing
    win.events.shown += shown
    win.events.loaded += loaded
    def quit_any():  # (from any thread)
        if win.native is not None:
            from System import Action  # type: ignore
            win.native.Invoke(Action(quit_app))

    def visible() -> bool:
        f = controls and controls._frame
        if f:
            return bool(f.u.IsWindowVisible(f.hwnd)) and not f.u.IsIconic(f.hwnd)
        return win.native is not None

    if on_ready:
        on_ready(Hooks(show, quit_any, visible, lambda: "icon" in tray))
    try:
        webview.start(private_mode=True, icon=str(ICON))  # (sizes and places in logical pixels)
    except Exception as e:  # (pythonnet or WebView2 missing, say: the Edge window instead)
        print(f"pywebview couldn't open its window ({e}); opening Edge instead.", flush=True)
        return False
    return True
