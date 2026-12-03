"""Whether a program is running, by its file name: the process list read straight from Windows, not by starting
tasklist each time. Read only: no process is opened or touched, the game's included.

The list comes in one call (NtQuerySystemInformation's process list, documented in winternl.h: about 4 ms with ~550
processes) into one buffer kept between looks (about 1.2 MB: a fresh one each look doubles the time); a Toolhelp snapshot
(about 10 ms) is the fallback.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

TH32CS_SNAPPROCESS = 0x00000002
INVALID = ctypes.c_void_p(-1).value
SYSTEM_PROCESS_INFORMATION = 5
STATUS_INFO_LENGTH_MISMATCH = -1073741820  # (0xC0000004)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]


class SYSTEM_PROCESS_INFO(ctypes.Structure):  # (winternl.h's start of SYSTEM_PROCESS_INFORMATION)
    _fields_ = [("NextEntryOffset", wintypes.ULONG), ("NumberOfThreads", wintypes.ULONG),
                ("Reserved1", ctypes.c_byte * 48), ("ImageName", UNICODE_STRING), ("BasePriority", wintypes.LONG),
                ("UniqueProcessId", ctypes.c_void_p)]


_k32 = None
_nt = None
_buf = None  # (the list's buffer, grown when the list outgrows it)


def _kernel32():
    global _k32
    if _k32 is None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
        k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        _k32 = k
    return _k32


def _ntdll():
    global _nt
    if _nt is None:
        n = ctypes.WinDLL("ntdll")
        n.NtQuerySystemInformation.restype = ctypes.c_long
        n.NtQuerySystemInformation.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                                               ctypes.POINTER(ctypes.c_ulong)]
        _nt = n
    return _nt


def _find_listed(want: str) -> list[int] | bool:
    """From the one-call list; False when Windows wouldn't give it."""
    global _buf
    nt = _ntdll()
    need = ctypes.c_ulong()
    for _ in range(4):
        if _buf is None:
            _buf = ctypes.create_string_buffer(max(need.value, 1 << 20) + 65536)
        buf = _buf
        st = nt.NtQuerySystemInformation(SYSTEM_PROCESS_INFORMATION, buf, len(buf), ctypes.byref(need))
        if st == STATUS_INFO_LENGTH_MISMATCH:
            _buf = None
            continue
        if st < 0:
            return False
        off, found = 0, []
        while True:
            e = SYSTEM_PROCESS_INFO.from_buffer(buf, off)
            n = e.ImageName
            if n.Length == len(want) * 2 and n.Buffer and ctypes.wstring_at(n.Buffer, n.Length // 2).lower() == want:
                found.append(int(e.UniqueProcessId))
            if not e.NextEntryOffset:
                return found
            off += e.NextEntryOffset
    return False


def _find_snapshot(want: str) -> list[int]:
    k = _kernel32()
    snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID:
        return []
    found = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == want:
                found.append(int(e.th32ProcessID))
            ok = k.Process32NextW(snap, ctypes.byref(e))
        return found
    finally:
        k.CloseHandle(snap)


def find_all(exe: str) -> list[int]:
    """The ids of every running process with this file name (any case)."""
    if os.name != "nt":
        return []
    want = exe.lower()
    got = _find_listed(want)
    return _find_snapshot(want) if got is False else got


def find(exe: str) -> int | None:
    """The id of a running process with this file name (any case), or None."""
    got = find_all(exe)
    return got[0] if got else None


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def image_path(pid: int) -> str | None:
    """The full path of a process's program file (asked with the least access there is: the player's own processes,
    no admin; nothing in the process is read or changed). None when Windows won't say."""
    if os.name != "nt":
        return None
    k = _kernel32()
    if not getattr(k, "_agps_path", False):
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR,
                                                 ctypes.POINTER(wintypes.DWORD)]
        k._agps_path = True
    h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        return buf.value if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else None
    finally:
        k.CloseHandle(h)
