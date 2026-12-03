"""The borderless window's own frame on Windows.

pywebview's frameless window has no frame at all: no resizing, no snapping. This puts Windows' own behavior back without
its look: the window keeps the styles a normal window has (resizable, a caption, minimize and maximize: so dragging
snaps, Win+arrows work, the taskbar minimizes and restores it), but its whole area is the page (WM_NCCALCSIZE gives no
frame). A few pixels round the page (the form's padding, in the app's background color) are the resize edges
(WM_NCHITTEST). The title bar is the page's own (`app-region: drag`, WebView2's non-client regions). Windows 11 rounds
the corners and DWM draws the shadow.
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

EDGE = 6  # (resize edges, in 96-dpi pixels)
ENDING = threading.Event()  # (Windows is signing out or shutting down: the window really closes, not to the tray)
WM_QUERYENDSESSION, WM_ENDSESSION = 0x0011, 0x0016

WM_SIZE, WM_NCDESTROY, WM_NCCALCSIZE, WM_NCHITTEST = 0x0005, 0x0082, 0x0083, 0x0084
WM_SYSCOMMAND, WM_NCLBUTTONDOWN = 0x0112, 0x00A1
SC_MINIMIZE, SC_MAXIMIZE, SC_RESTORE, SC_CLOSE = 0xF020, 0xF030, 0xF120, 0xF060
SIZE_RESTORED, SIZE_MAXIMIZED = 0, 2
HTCAPTION = 2
GWL_STYLE, GWLP_WNDPROC = -16, -4
WS_CAPTION, WS_THICKFRAME, WS_SYSMENU, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00C00000, 0x00040000, 0x00080000, 0x00020000, 0x00010000
SWP_FRAMECHANGED = 0x0020 | 0x0002 | 0x0001 | 0x0004 | 0x0010  # (and NOMOVE, NOSIZE, NOZORDER, NOACTIVATE)
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND = 33, 2

# hit-test codes by (left, right, top, bottom)
HITS = {(True, False, False, False): 10, (False, True, False, False): 11, (False, False, True, False): 12,
        (True, False, True, False): 13, (False, True, True, False): 14, (False, False, False, True): 15,
        (True, False, False, True): 16, (False, True, False, True): 17}

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]


def _user32():
    u = ctypes.windll.user32
    u.SetWindowLongPtrW.restype = ctypes.c_void_p
    u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    u.CallWindowProcW.restype = LRESULT
    u.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    return u


def hit(x: int, y: int, rect: tuple[int, int, int, int], edge: int) -> int | None:
    """The resize edge or corner a screen point is on (its hit-test code), or None inside."""
    left, top, right, bottom = rect
    key = (x < left + edge, x >= right - edge, y < top + edge, y >= bottom - edge)
    return HITS.get(key)


class Frame:
    """A WinForms window (pywebview's form, frameless) given Windows' resizing, snapping and maximizing back."""

    def __init__(self, form, size: tuple[int, int] | None = None, edge: int = EDGE):
        """`size`: the window's width and height as asked (logical pixels). pywebview sizes the window and then makes it
        frameless, which WinForms does keeping the inside's size: a normal frame's width and height came off it."""
        self.u = _user32()
        self.form = form
        self.hwnd = wintypes.HWND(form.Handle.ToInt64())
        self.edge = edge
        rc = wintypes.RECT()
        self.u.GetWindowRect(self.hwnd, ctypes.byref(rc))
        if size:
            rc.right, rc.bottom = rc.left + round(size[0] * self.scale()), rc.top + round(size[1] * self.scale())
        self._proc = WNDPROC(self.proc)  # (kept: Windows calls it)
        self._orig = self.u.SetWindowLongPtrW(self.hwnd, GWLP_WNDPROC, ctypes.cast(self._proc, ctypes.c_void_p))
        style = self.u.GetWindowLongPtrW(self.hwnd, GWL_STYLE)
        self.u.SetWindowLongPtrW(self.hwnd, GWL_STYLE,
                                 style | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        pref = ctypes.c_int(DWMWCP_ROUND)
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(self.hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), 4)
        except OSError:
            pass  # (before Windows 11: square corners)
        self.u.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED)
        if not self.maximized():  # (the size asked for, whatever the frame changes did to it)
            self.u.SetWindowPos(self.hwnd, None, rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top, 0x0004 | 0x0010)
        self.pad(not self.maximized())

    def scale(self) -> float:
        try:
            return self.u.GetDpiForWindow(self.hwnd) / 96
        except AttributeError:
            return 1.0

    def maximized(self) -> bool:
        return bool(self.u.IsZoomed(self.hwnd))

    def pad(self, on: bool) -> None:
        """The resize edges round the page: none while maximized."""
        from System.Windows.Forms import Padding  # type: ignore
        n = round(self.edge * self.scale()) if on else 0
        if self.form.Padding.Left != n:
            self.form.Padding = Padding(n)

    def proc(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_NCCALCSIZE and wp:
                if self.maximized():  # (a maximized window reaches past the screen by its frame: keep the page on it)
                    p = ctypes.cast(lp, ctypes.POINTER(NCCALCSIZE_PARAMS)).contents
                    dpi = self.u.GetDpiForWindow(hwnd)
                    pad = self.u.GetSystemMetricsForDpi(92, dpi)  # SM_CXPADDEDBORDER
                    fx = self.u.GetSystemMetricsForDpi(32, dpi) + pad  # SM_CXFRAME
                    fy = self.u.GetSystemMetricsForDpi(33, dpi) + pad  # SM_CYFRAME
                    r = p.rgrc[0]
                    r.left, r.top, r.right, r.bottom = r.left + fx, r.top + fy, r.right - fx, r.bottom - fy
                return 0  # (no frame: the page is the whole window)
            if msg == WM_NCHITTEST and not self.maximized():
                x, y = ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short((lp >> 16) & 0xFFFF).value
                rc = wintypes.RECT()
                self.u.GetWindowRect(hwnd, ctypes.byref(rc))
                code = hit(x, y, (rc.left, rc.top, rc.right, rc.bottom), round(self.edge * self.scale()))
                if code:
                    return code
            if msg in (WM_QUERYENDSESSION, WM_ENDSESSION):
                ENDING.set()
            if msg == WM_SIZE and wp in (SIZE_RESTORED, SIZE_MAXIMIZED):
                self.pad(wp == SIZE_RESTORED)
            if msg == WM_NCDESTROY:
                self.u.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, self._orig)
        except Exception:  # (never break the window over a frame detail)
            pass
        return self.u.CallWindowProcW(self._orig, hwnd, msg, wp, lp)

    # -- the page's title bar buttons (from any thread: posted to the window) -----------------------------------------
    def command(self, sc: int) -> None:
        self.u.PostMessageW(self.hwnd, WM_SYSCOMMAND, sc, 0)


class Tray:
    """The app's icon in the tray (WinForms' NotifyIcon, which pywebview's WinForms brings): a click opens the window,
    its menu has Open and Quit. Made on the window's thread."""

    def __init__(self, icon_path, on_open, on_quit):
        from System.Drawing import Font, FontStyle, Icon  # type: ignore
        from System.Windows.Forms import ContextMenuStrip, MouseButtons, NotifyIcon, ToolStripMenuItem  # type: ignore
        self.icon = NotifyIcon()
        self.icon.Icon = Icon(str(icon_path))
        self.icon.Text = "AzerothGPS Collector"
        menu = ContextMenuStrip()
        open_item, quit_item = ToolStripMenuItem("Open"), ToolStripMenuItem("Quit")
        open_item.Font = Font(open_item.Font, FontStyle.Bold)  # (what a click does)
        open_item.Click += lambda s, e: on_open()
        quit_item.Click += lambda s, e: on_quit()
        menu.Items.Add(open_item)
        menu.Items.Add(quit_item)
        self.icon.ContextMenuStrip = menu
        self.icon.MouseClick += lambda s, e: on_open() if e.Button == MouseButtons.Left else None
        self.icon.Visible = True

    def note(self, title: str, text: str) -> None:
        from System.Windows.Forms import ToolTipIcon  # type: ignore
        self.icon.ShowBalloonTip(6000, title, text, ToolTipIcon.Info)

    def remove(self) -> None:
        self.icon.Visible = False
        self.icon.Dispose()


class Controls:
    """What the page's own title bar calls (pywebview's js_api: window.pywebview.api.*)."""

    def __init__(self):
        self._frame: Frame | None = None

    def minimize(self):
        if self._frame:
            self._frame.command(SC_MINIMIZE)

    def toggle_maximize(self):
        if self._frame:
            self._frame.command(SC_RESTORE if self._frame.maximized() else SC_MAXIMIZE)

    def close(self):
        if self._frame:
            self._frame.command(SC_CLOSE)  # (as Alt+F4: the window's closing, its place saved)

    def maximized(self):
        return bool(self._frame and self._frame.maximized())

    def drag(self):
        """The title bar pressed: Windows' own move from here (snapping, dragging off a maximized window), as a
        caption's. (Where WebView2's `app-region: drag` takes the press itself, the page never asks.)"""
        f = self._frame
        if not f:
            return
        pt = wintypes.POINT()
        f.u.GetCursorPos(ctypes.byref(pt))
        f.u.ReleaseCapture()
        f.u.PostMessageW(f.hwnd, WM_NCLBUTTONDOWN, HTCAPTION, ((pt.y & 0xFFFF) << 16) | (pt.x & 0xFFFF))
