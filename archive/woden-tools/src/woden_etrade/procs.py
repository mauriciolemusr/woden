"""Child process list and kill, with no extra dependency.

The browser login starts a Playwright driver (node) and a browser, plus the
browser's own helper processes. The watchdog and the browser close step use
this module to be sure none of them stays after the command ends.
"""

import os
import subprocess
import sys


def _snapshot_windows() -> list[tuple[int, int, str]]:
    """(pid, parent pid, exe name) for every process, from a Toolhelp snapshot."""
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if handle in (None, wintypes.HANDLE(-1).value):
        return []
    found: list[tuple[int, int, str]] = []
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        ok = kernel.Process32FirstW(handle, ctypes.byref(entry))
        while ok:
            found.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile))
            ok = kernel.Process32NextW(handle, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(handle)
    return found


def _snapshot_posix() -> list[tuple[int, int, str]]:
    out = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,comm="], capture_output=True, text=True, check=False
    ).stdout
    found = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            found.append((int(parts[0]), int(parts[1]), parts[2]))
    return found


def snapshot() -> list[tuple[int, int, str]]:
    return _snapshot_windows() if sys.platform == "win32" else _snapshot_posix()


def descendants(root_pid: int | None = None, rows=None) -> list[tuple[int, str]]:
    """(pid, name) of every child, grandchild and so on of `root_pid`."""
    root = os.getpid() if root_pid is None else root_pid
    rows = snapshot() if rows is None else rows
    children: dict[int, list[tuple[int, str]]] = {}
    for pid, parent, name in rows:
        children.setdefault(parent, []).append((pid, name))
    found: list[tuple[int, str]] = []
    seen = {root}
    stack = [root]
    while stack:
        for pid, name in children.get(stack.pop(), []):
            if pid not in seen:
                seen.add(pid)
                found.append((pid, name))
                stack.append(pid)
    return found


def _kill(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            check=False,
            timeout=10,
        )
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def kill_descendants(root_pid: int | None = None) -> list[int]:
    """Kill the whole process tree under `root_pid` (default: this process).

    Never kills `root_pid` itself. Returns the pids that were found.
    """
    root = os.getpid() if root_pid is None else root_pid
    rows = snapshot()
    found = descendants(root, rows)
    direct = {pid for pid, parent, _ in rows if parent == root}
    for pid, _name in found:
        if pid in direct:
            _kill(pid)  # taskkill /T takes the subtree of each direct child
    for pid, _name in found:  # a leftover whose parent is already gone
        if pid not in direct:
            _kill(pid)
    return [pid for pid, _ in found]


def alive(pid: int) -> bool:
    return any(p == pid for p, _, _ in snapshot())
