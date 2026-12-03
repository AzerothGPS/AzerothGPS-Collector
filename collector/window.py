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

    def __init__(self, show, quit, visible):
        self.show, self.quit, self.visible = show, quit, visible


def run(url: str, config: Config, hidden: bool = False, on_ready=None, should_quit=None) -> bool:
    """The app in its own window, and its tray icon, until the tray's Quit (or Windows signing out; or the window's X
    with "Close to the system tray" off; or `should_quit()` saying so as it closes). `hidden`: start in the tray only.
    `on_ready(Hooks)`: showing it, quitting, whether it's shown, from any thread (a second start brings this one up; an
    app started with WoW ends after it). False when pywebview isn't installed or can't open a window."""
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

    def closing(*a):  # (on the window's thread: False keeps it open)
        save()
        icon = tray.get("icon")
        if icon and config["closeToTray"] and not quitting["on"] and not winframe.ENDING.is_set()                 and not (should_quit and should_quit()):
            win.native.Hide()
            if not config["trayNoted"]:
                icon.note(APP_NAME + " is still running",
                          "It's in the tray, by the clock, so it keeps sending what you collect. Right-click the icon to quit.")
                config.update(trayNoted=True)
            return False
        if icon:
            icon.remove()
            tray.clear()
        return True

    def shown(*a):  # (the frame and the tray icon, on the window's own thread)
        if os.name != "nt":
            return
        from System import Action  # type: ignore
        form = win.native

        def setup():
            if frameless:
                controls._frame = winframe.Frame(form, (g["width"], g["height"]))
            if "icon" not in tray:
                tray["icon"] = winframe.Tray(ICON, show_now, quit_app)
        form.Invoke(Action(setup))

    win.events.resized += resized
    win.events.moved += moved
    win.events.closing += closing
    win.events.shown += shown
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
        on_ready(Hooks(show, quit_any, visible))
    try:
        webview.start(private_mode=True, icon=str(ICON))  # (sizes and places in logical pixels)
    except Exception as e:  # (pythonnet or WebView2 missing, say: the Edge window instead)
        print(f"pywebview couldn't open its window ({e}); opening Edge instead.", flush=True)
        return False
    return True
