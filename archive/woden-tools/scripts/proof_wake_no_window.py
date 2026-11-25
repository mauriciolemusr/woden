"""Manual proof that a wake launch opens no window. Not part of pytest. Windows only.

Run:  uv run python scripts/proof_wake_no_window.py [--runs 3] [--with-old]

It copies the real shape: a parent with a hidden console (CREATE_NO_WINDOW, as Hermes cron starts
tape_watch.py) calls the start function for a harmless console command, then exits at once. The
commands are `hermes --version` (the real launcher exe that starts python.exe) and a `cmd /c ping`
that runs about 7 s. It starts no Woden session and sends nothing.

While a case runs, it records:
  - new WindowsTerminal.exe / OpenConsole.exe processes (WezTerm's own OpenConsole is left out)
  - new visible Windows Terminal or console windows, and new titles on them
  - for the child: alive 3 s after the parent exited, and its exit code when it ends by itself

B (default) uses `wake.start_hermes`, `--runs` times. A (`--with-old`) first runs the old flags ONCE
on the ping command, to show that the detector sees the window. A flashes one window on the screen.

The detector sees the whole desktop. A live wake (or any new terminal) during a case counts as a
failure: compare the case's start time with the launch time, then run B again.

Exit 0 only if every B case shows 0 new terminal processes, 0 new windows and 0 new titles, each
ping child is alive after 3 s and ends with code 0, and (with --with-old) A is detected.
"""

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes

from woden_data import wake

CREATE_NO_WINDOW = 0x08000000
OLD_FLAGS = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
TERMINALS = ("windowsterminal.exe", "openconsole.exe")
COMMANDS = {
    "hermes": [wake.HERMES_EXE, "--version"],
    "ping": ["cmd", "/c", "ping -n 8 127.0.0.1 >NUL"],
}
SETTLE_S = 5  # keep watching after the child ended: a window can show late


# ---------------------------------------------------------------- parent (the cron script's role)


def parent(mode: str, name: str) -> None:
    """Start one command like tape_watch does, print the facts, exit at once."""
    command = COMMANDS[name]
    used = []
    real_popen = subprocess.Popen

    def recording_popen(cmd, **kwargs):
        proc = real_popen(cmd, **kwargs)  # a refused breakaway raises here and is not recorded
        used.append(kwargs.get("creationflags", 0))
        return proc

    subprocess.Popen = recording_popen
    if mode == "old":
        quiet = subprocess.DEVNULL
        pid = subprocess.Popen(command, stdin=quiet, stdout=quiet, stderr=quiet, creationflags=OLD_FLAGS).pid
    else:
        pid = wake.start_hermes(command)
    print(json.dumps({"pid": pid, "flags": used[-1], "wake": wake.__file__}), flush=True)
    os._exit(0)  # no wait for the child


# ---------------------------------------------------------------- detector (read only, no Add-Type)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
user32.EnumWindows.argtypes = [ENUM_PROC, wintypes.LPARAM]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]


def processes() -> dict[int, str]:
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    out = {}
    ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
    while ok:
        out[entry.th32ProcessID] = entry.szExeFile
        ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    kernel32.CloseHandle(snapshot)
    return out


def image_path(pid: int) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    buf = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(len(buf))
    ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
    kernel32.CloseHandle(handle)
    return buf.value if ok else ""


def windows(procs: dict[int, str]) -> dict[int, tuple[int, str]]:
    """{hwnd: (pid, title)} of each visible Windows Terminal or classic console window."""
    out = {}

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, len(cls))
            if procs.get(pid.value, "").lower() == "windowsterminal.exe" or cls.value == "ConsoleWindowClass":
                title = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, title, len(title))
                out[hwnd] = (pid.value, title.value)
        return True

    user32.EnumWindows(ENUM_PROC(each), 0)
    return out


class Watcher(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        procs = processes()
        base = windows(procs)
        self.seen_pids = set(procs)
        self.seen_windows = set(base)
        self.seen_titles = set(base.values())
        self.new_terminals, self.new_windows, self.new_titles = [], [], []
        self.stop = threading.Event()

    def run(self):
        while not self.stop.is_set():
            procs = processes()
            for pid, name in procs.items():
                if pid in self.seen_pids:
                    continue
                self.seen_pids.add(pid)
                if name.lower() in TERMINALS and "wezterm" not in image_path(pid).lower():
                    self.new_terminals.append(f"{name} pid={pid}")
            for hwnd, (pid, title) in windows(procs).items():
                if hwnd not in self.seen_windows:
                    self.seen_windows.add(hwnd)
                    self.new_windows.append(f"hwnd={hwnd} pid={pid} title={title!r}")
                if title and (pid, title) not in self.seen_titles:
                    self.seen_titles.add((pid, title))
                    self.new_titles.append(f"pid={pid} title={title!r}")
            time.sleep(0.05)


# ---------------------------------------------------------------- one case


def run_case(label: str, mode: str, name: str) -> dict:
    watcher = Watcher()
    watcher.start()
    at = time.strftime("%H:%M:%S")
    began = time.monotonic()
    done = subprocess.run(
        [sys.executable, __file__, "--parent", mode, name],
        capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=60, check=True,
    )
    parent_gone = time.monotonic()
    facts = json.loads(done.stdout.strip().splitlines()[-1])
    handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, facts["pid"])  # SYNCHRONIZE | QUERY_LIMITED
    time.sleep(3)
    alive_3s = wake.pid_alive(facts["pid"])
    exit_code, gone_by_s = None, None
    if handle:
        if kernel32.WaitForSingleObject(handle, 60_000) == 0:
            gone_by_s = round(time.monotonic() - parent_gone, 1)
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            exit_code = code.value
        kernel32.CloseHandle(handle)
    time.sleep(SETTLE_S)
    watcher.stop.set()
    watcher.join()
    result = {
        "label": label,
        "command": name,
        "at": at,
        "pid": facts["pid"],
        "flags": f"0x{facts['flags']:08X}",
        "parent_s": round(parent_gone - began, 1),
        "alive_3s_after_parent": alive_3s,
        "child_gone_by_s_after_parent": gone_by_s,  # not below 3: first look is after 3 s
        "child_exit_code": exit_code,
        "new_terminal_processes": len(watcher.new_terminals),
        "new_windows": len(watcher.new_windows),
        "new_titles": len(watcher.new_titles),
    }
    print(json.dumps(result))
    for line in watcher.new_terminals + watcher.new_windows + watcher.new_titles:
        print("    " + line)
    sys.stdout.flush()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=int, default=3, help="B runs; each run does both commands")
    ap.add_argument("--with-old", action="store_true", help="run the old flags once first (one window flashes)")
    ap.add_argument("--parent", nargs=2, metavar=("MODE", "COMMAND"), help=argparse.SUPPRESS)
    args = ap.parse_args()
    if os.name != "nt":
        print("Windows only", file=sys.stderr)
        return 2
    if args.parent:
        parent(*args.parent)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(f"wake module: {wake.__file__}")
    failures = []
    if args.with_old:
        a = run_case("A old flags", "old", "ping")
        if not (a["new_terminal_processes"] or a["new_windows"] or a["new_titles"]):
            failures.append("A: the detector saw nothing")
    for run in range(1, args.runs + 1):
        for name in COMMANDS:
            b = run_case(f"B run {run}", "new", name)
            if b["new_terminal_processes"] or b["new_windows"] or b["new_titles"]:
                failures.append(f"B run {run} {name}: a terminal process, window or title appeared")
            if name == "ping" and not (b["alive_3s_after_parent"] and b["child_exit_code"] == 0):
                failures.append(f"B run {run} {name}: the child did not live on and end with code 0")
    print("PASS" if not failures else "FAIL\n  " + "\n  ".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
