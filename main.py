"""Entry point."""
import ctypes
import sys

import config


def already_running():
    """
    True if another launcher is open (and brings it to the front). A second
    copy would run crash recovery at startup and pull the mods out of a game
    that is being played right now.
    """
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # The handle is kept on purpose: Windows frees it when the process ends.
    already_running.handle = kernel32.CreateMutexW(None, False, "Local\\" + config.APP_NAME)
    if ctypes.get_last_error() != 183:   # ERROR_ALREADY_EXISTS
        return False
    user32 = ctypes.windll.user32
    for texts in config.LANG.values():
        hwnd = user32.FindWindowW(None, texts["title"])
        if hwnd:
            user32.ShowWindow(hwnd, 9)   # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            break
    return True


if __name__ == "__main__":
    if already_running():
        sys.exit(0)
    from ui.app import ModLauncher
    ModLauncher().mainloop()
