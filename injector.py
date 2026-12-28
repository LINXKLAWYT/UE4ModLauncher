"""
Loads a .dll into a game the launcher has just started (Windows only).

It is the ordinary LoadLibrary method, on purpose without any attempt to hide:
the target is always a process from the game's own folder, and the caller
refuses games that ship an anti-cheat (see find_anticheat).
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes

import config

ANTICHEAT_NAMES = ("easyanticheat", "battleye", "start_protected_game",
                   "anticheatexpert", "equ8", "xigncode", "nprotect", "gameguard")

PROCESS_RIGHTS = 0x0002 | 0x0008 | 0x0010 | 0x0020 | 0x0400  # thread, memory r/w, query
MEM_COMMIT_RESERVE, MEM_RELEASE, PAGE_READWRITE = 0x3000, 0x8000, 0x04


class InjectError(Exception):
    """str(e) is a translation key: inject_denied, inject_32bit, inject_failed."""


def find_anticheat(*folders):
    """Name of an anti-cheat found directly inside any of `folders`, or None."""
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if any(a in name.lower().replace(" ", "").replace("_", "") or a in name.lower()
                   for a in ANTICHEAT_NAMES):
                return name
    return None


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    H, P, D, S = wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t
    for name, res, args in (
        ("OpenProcess", H, (D, wintypes.BOOL, D)),
        ("IsWow64Process", wintypes.BOOL, (H, ctypes.POINTER(wintypes.BOOL))),
        ("VirtualAllocEx", P, (H, P, S, D, D)),
        ("VirtualFreeEx", wintypes.BOOL, (H, P, S, D)),
        ("WriteProcessMemory", wintypes.BOOL, (H, P, P, S, ctypes.POINTER(S))),
        ("GetModuleHandleW", H, (wintypes.LPCWSTR,)),
        ("GetProcAddress", P, (H, ctypes.c_char_p)),
        ("CreateRemoteThread", H, (H, P, S, P, P, D, ctypes.POINTER(D))),
        ("WaitForSingleObject", D, (H, D)),
        ("GetExitCodeThread", wintypes.BOOL, (H, ctypes.POINTER(D))),
        ("CloseHandle", wintypes.BOOL, (H,)),
    ):
        fn = getattr(k, name)
        fn.restype, fn.argtypes = res, args
    return k


def inject(pid, dll_path, timeout=30):
    """Loads `dll_path` into process `pid`. Raises InjectError."""
    if sys.platform != "win32":
        raise InjectError("inject_failed")
    dll_path = os.path.abspath(dll_path)
    k = _kernel32()

    def fail(key, step):
        config.log.error("Inject %s into %s: %s, error %s", dll_path, pid, step, ctypes.get_last_error())
        raise InjectError(key)

    process = k.OpenProcess(PROCESS_RIGHTS, False, pid)
    if not process:
        fail("inject_denied" if ctypes.get_last_error() == 5 else "inject_failed", "OpenProcess")
    remote = thread = None
    finished = True
    try:
        wow64 = wintypes.BOOL()
        if k.IsWow64Process(process, ctypes.byref(wow64)) and wow64.value:
            fail("inject_32bit", "32-bit game")
        path = ctypes.create_unicode_buffer(dll_path)
        size = ctypes.sizeof(path)
        remote = k.VirtualAllocEx(process, None, size, MEM_COMMIT_RESERVE, PAGE_READWRITE)
        if not remote or not k.WriteProcessMemory(process, remote, path, size, None):
            fail("inject_failed", "write path")
        # kernel32 is loaded at the same address in every 64-bit process.
        load = k.GetProcAddress(k.GetModuleHandleW("kernel32.dll"), b"LoadLibraryW")
        thread = k.CreateRemoteThread(process, None, 0, load, remote, 0, None)
        if not thread:
            fail("inject_failed", "CreateRemoteThread")
        finished = k.WaitForSingleObject(thread, timeout * 1000) == 0
        code = wintypes.DWORD()
        k.GetExitCodeThread(thread, ctypes.byref(code))
        if not finished or not code.value:   # LoadLibrary returned NULL
            fail("inject_failed", "LoadLibrary")
        config.log.info("Injected %s into process %s", os.path.basename(dll_path), pid)
    finally:
        if thread:
            k.CloseHandle(thread)
        if remote and finished:   # still in use if LoadLibrary has not returned
            k.VirtualFreeEx(process, remote, 0, MEM_RELEASE)
        k.CloseHandle(process)


def has_window(pid):
    """True once the process shows a window, i.e. it has really started up."""
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            found.append(hwnd)
            return False
        return True
    user32.EnumWindows(check, 0)
    return bool(found)


def wait_for_game(find_pid, stop, delay, timeout=180):
    """
    Waits until find_pid() returns a process that has a window, plus `delay`
    seconds. Returns its pid, or None if it never appeared / the game closed.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not stop.is_set():
        pid = find_pid()
        if pid and has_window(pid):
            if stop.wait(delay):
                return None
            return pid if find_pid() == pid else None
        stop.wait(0.5)
    return None
