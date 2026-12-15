"""Windows facts and calls for the headed browser window (ctypes, no dependency).

The headed login must show a window on the user's desktop. A browser started from
a background agent can get a hidden or minimized window. This module finds the
top-level windows of a process tree, reports their state, and forces them to show.
Every function is safe to call on a platform that is not Windows: it returns an
empty result.
"""

import os
import sys
from dataclasses import dataclass

WINDOW_CLASS = "Chrome_WidgetWin_1"
MIN_WIDTH, MIN_HEIGHT = 200, 120  # a real browser window, not a helper window

SW_SHOWNORMAL = 1
SW_RESTORE = 9
SWP_SHOWWINDOW = 0x0040
HWND_TOP = 0
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
GW_HWNDPREV = 3
DWMWA_CLOAKED = 14
MONITOR_DEFAULTTONULL = 0
MONITOR_DEFAULTTOPRIMARY = 1
SM_CXSCREEN, SM_CYSCREEN = 0, 1
STARTF_USESHOWWINDOW = 0x1
SW_HIDE = 0
UOI_NAME = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    visible: bool
    minimized: bool
    rect: tuple[int, int, int, int]  # left, top, right, bottom
    on_monitor: bool
    covered_by: int = 0  # visible windows above it in the stacking that overlap its rectangle

    @property
    def size(self) -> tuple[int, int]:
        return self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]

    @property
    def shown(self) -> bool:
        """Visible, not minimized, on a monitor, and big enough to be the browser window."""
        width, height = self.size
        return (
            self.visible
            and not self.minimized
            and self.on_monitor
            and width >= MIN_WIDTH
            and height >= MIN_HEIGHT
        )


def available() -> bool:
    return sys.platform == "win32"


def _libs():
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
    user.MonitorFromRect.restype = wintypes.HANDLE
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.GetSystemMetrics.argtypes = [ctypes.c_int]
    user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetWindow.restype = wintypes.HWND
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetProcessWindowStation.restype = wintypes.HANDLE
    user.GetThreadDesktop.argtypes = [wintypes.DWORD]
    user.GetThreadDesktop.restype = wintypes.HANDLE
    user.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.GetCurrentThreadId.restype = wintypes.DWORD
    kernel.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    return ctypes, wintypes, user, kernel


# ---- facts about this process ----------------------------------------------


def session_id(pid: int | None = None) -> int | None:
    if not available():
        return None
    ctypes, wintypes, _user, kernel = _libs()
    out = wintypes.DWORD()
    ok = kernel.ProcessIdToSessionId(os.getpid() if pid is None else pid, ctypes.byref(out))
    return int(out.value) if ok else None


def _object_name(handle) -> str:
    ctypes, wintypes, user, _kernel = _libs()
    buffer = ctypes.create_unicode_buffer(256)
    needed = wintypes.DWORD()
    ok = user.GetUserObjectInformationW(
        handle, UOI_NAME, buffer, ctypes.sizeof(buffer), ctypes.byref(needed)
    )
    return buffer.value if ok else "?"


def station_and_desktop() -> str:
    """`WinSta0\\Default` for a process on the interactive desktop."""
    if not available():
        return ""
    _ctypes, _wintypes, user, kernel = _libs()
    station = _object_name(user.GetProcessWindowStation())
    desktop = _object_name(user.GetThreadDesktop(kernel.GetCurrentThreadId()))
    return f"{station}\\{desktop}"


def startup_flags() -> tuple[int, int]:
    """(dwFlags, wShowWindow) of this process. SW_HIDE with STARTF_USESHOWWINDOW is the trap."""
    if not available():
        return 0, 0
    ctypes, wintypes, _user, kernel = _libs()

    class StartupInfo(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
        ]

    info = StartupInfo()
    info.cb = ctypes.sizeof(info)
    kernel.GetStartupInfoW.argtypes = [ctypes.POINTER(StartupInfo)]
    kernel.GetStartupInfoW(ctypes.byref(info))
    return int(info.dwFlags), int(info.wShowWindow)


def in_job(pid: int | None = None) -> bool | None:
    """True if the process runs in a job object."""
    if not available():
        return None
    ctypes, wintypes, _user, kernel = _libs()
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    handle = kernel.GetCurrentProcess() if pid is None else kernel.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, pid
    )
    if not handle:
        return None
    result = wintypes.BOOL()
    ok = kernel.IsProcessInJob(handle, None, ctypes.byref(result))
    if pid is not None:
        kernel.CloseHandle(handle)
    return bool(result.value) if ok else None


# ---- the browser windows ----------------------------------------------------


def _cloaked(hwnd) -> bool:
    """True for a window the shell hides on purpose (virtual desktop, store app shell)."""
    import ctypes
    from ctypes import wintypes

    try:
        dwm = ctypes.WinDLL("dwmapi")
        value = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(value), 4)
        return bool(value.value)
    except Exception:
        return False


def covering_windows(hwnd: int) -> int:
    """How many visible, not minimized, not cloaked windows sit above `hwnd` and overlap it."""
    if not available():
        return 0
    ctypes, wintypes, user, _kernel = _libs()
    mine = wintypes.RECT()
    user.GetWindowRect(hwnd, ctypes.byref(mine))
    count = 0
    above = user.GetWindow(hwnd, GW_HWNDPREV)
    while above:
        if user.IsWindowVisible(above) and not user.IsIconic(above) and not _cloaked(above):
            other = wintypes.RECT()
            user.GetWindowRect(above, ctypes.byref(other))
            wide = min(mine.right, other.right) - max(mine.left, other.left)
            high = min(mine.bottom, other.bottom) - max(mine.top, other.top)
            if wide > 50 and high > 50:
                count += 1
        above = user.GetWindow(above, GW_HWNDPREV)
    return count


def foreground_pid() -> int | None:
    if not available():
        return None
    ctypes, wintypes, user, _kernel = _libs()
    owner = wintypes.DWORD()
    user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(owner))
    return int(owner.value) or None


def browser_windows(pids: set[int]) -> list[WindowInfo]:
    """Top-level `Chrome_WidgetWin_1` windows that belong to one of `pids`."""
    if not available() or not pids:
        return []
    ctypes, wintypes, user, _kernel = _libs()
    found: list[WindowInfo] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _param):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value not in pids:
            return True
        name = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(hwnd, name, 256)
        if name.value != WINDOW_CLASS:
            return True
        rect = wintypes.RECT()
        user.GetWindowRect(hwnd, ctypes.byref(rect))
        monitor = user.MonitorFromRect(ctypes.byref(rect), MONITOR_DEFAULTTONULL)
        found.append(
            WindowInfo(
                hwnd=int(hwnd or 0),
                pid=int(owner.value),
                visible=bool(user.IsWindowVisible(hwnd)),
                minimized=bool(user.IsIconic(hwnd)),
                rect=(rect.left, rect.top, rect.right, rect.bottom),
                on_monitor=bool(monitor),
                covered_by=covering_windows(hwnd) if user.IsWindowVisible(hwnd) else 0,
            )
        )
        return True

    user.EnumWindows(callback_type(visit), 0)
    return found


def any_shown(pids: set[int]) -> bool:
    return any(window.shown for window in browser_windows(pids))


def hide(pids: set[int]) -> int:
    """Hide every visible browser window of `pids` (`ShowWindow(SW_HIDE)`). Returns how many.

    The hidden mode of the login uses this. It never raises a window and never asks for the focus.
    """
    if not available() or not pids:
        return 0
    _ctypes, _wintypes, user, _kernel = _libs()
    hidden = 0
    for window in browser_windows(pids):
        if window.visible:
            user.ShowWindow(window.hwnd, SW_HIDE)
            hidden += 1
    return hidden


def any_visible(pids: set[int]) -> bool:
    """True if one browser window of `pids` is visible on a monitor, whatever its size."""
    return any(window.visible and window.on_monitor for window in browser_windows(pids))


def force_show(pids: set[int], left: int = 80, top: int = 80, width: int = 1280, height: int = 900) -> int:
    """Show every big browser window of `pids` on the primary monitor. Returns how many it moved.

    ShowWindow(SW_RESTORE) undoes a minimize. SetWindowPos puts the window on the
    primary monitor (its size is cut to the screen). SetForegroundWindow is best effort:
    Windows may refuse it for a background process, and that is not an error.
    """
    if not available():
        return 0
    _ctypes, _wintypes, user, _kernel = _libs()
    screen_w, screen_h = user.GetSystemMetrics(SM_CXSCREEN), user.GetSystemMetrics(SM_CYSCREEN)
    width, height = min(width, max(MIN_WIDTH, screen_w - 2 * left)), min(height, max(MIN_HEIGHT, screen_h - 2 * top))
    moved = 0
    for window in browser_windows(pids):
        width_now, height_now = window.size
        if not window.minimized and (width_now < MIN_WIDTH or height_now < MIN_HEIGHT):
            continue  # a helper window of the browser, not the main window
        user.ShowWindow(window.hwnd, SW_RESTORE)
        user.ShowWindow(window.hwnd, SW_SHOWNORMAL)
        user.SetWindowPos(window.hwnd, HWND_TOP, left, top, width, height, SWP_SHOWWINDOW)
        # Topmost, then not topmost: puts the window above the others with no focus right.
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
        user.SetWindowPos(window.hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        user.SetWindowPos(window.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
        try:
            user.SetForegroundWindow(window.hwnd)
        except Exception:
            pass
        moved += 1
    return moved
