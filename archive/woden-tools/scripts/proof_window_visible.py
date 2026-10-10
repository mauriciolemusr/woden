"""Manual proof that the headed browser window is visible on the desktop. Not part of pytest.

Run:  uv run python scripts/proof_window_visible.py [--browser msedge] [--hold 2]

It starts the same `PlaywrightDriver` as `login --headed` (a temp profile), opens
about:blank only, and prints the facts that decide if a window shows:

  - the Windows session id of this process and of explorer.exe
  - the window station and desktop (expect WinSta0\\Default)
  - the STARTUPINFO of this process (STARTF_USESHOWWINDOW + SW_HIDE is a trap: a
    hidden parent passes it down and Chromium uses it for its first window)
  - job object membership
  - per top-level browser window (class Chrome_WidgetWin_1): visible, minimized,
    rectangle, on a monitor

Then it closes the browser and shows that no process stays.
Exit 0 only if at least one browser window is visible, not minimized, and on a monitor.

No E*TRADE URL is opened. No secret is read. A window can show for a few seconds.
"""

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

from woden_etrade import procs, winwin
from woden_etrade.browser import PlaywrightDriver

WATCH_NAMES = ("msedge", "chrome", "chromium", "node")


def explorer_sessions() -> list[int]:
    return [
        winwin.session_id(pid)
        for pid, _parent, name in procs.snapshot()
        if name.lower() == "explorer.exe"
    ]


def print_process_facts() -> None:
    flags, show = winwin.startup_flags()
    use_show = bool(flags & winwin.STARTF_USESHOWWINDOW)
    print("process facts")
    print(f"  python pid={os.getpid()} session={winwin.session_id()}")
    print(f"  explorer.exe sessions={explorer_sessions()}")
    print(f"  window station and desktop={winwin.station_and_desktop()}")
    print(
        f"  startupinfo dwFlags=0x{flags:x} USESHOWWINDOW={use_show} wShowWindow={show}"
        f"{' (SW_HIDE: first browser window may start hidden)' if use_show and show == winwin.SW_HIDE else ''}"
    )
    print(f"  in a job object={winwin.in_job()}")


def print_windows(title: str, pids: set[int]) -> list[winwin.WindowInfo]:
    windows = winwin.browser_windows(pids)
    print(f"{title}: {len(windows)} top-level {winwin.WINDOW_CLASS} windows in the browser tree")
    for window in windows:
        print(
            f"  hwnd={window.hwnd:#x} pid={window.pid} visible={window.visible} "
            f"minimized={window.minimized} rect={window.rect} size={window.size} "
            f"on_monitor={window.on_monitor} covered_by={window.covered_by} shown={window.shown}"
        )
    return windows


def watched(rows):
    return {pid: name for pid, _parent, name in rows if any(w in name.lower() for w in WATCH_NAMES)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", default="msedge")
    ap.add_argument("--hold", type=float, default=2.0, help="seconds to wait for the window to settle")
    args = ap.parse_args()
    if not winwin.available():
        print("not Windows: nothing to prove")
        return 1
    print_process_facts()
    ok = False
    driver = None
    tree: set[int] = set()
    with tempfile.TemporaryDirectory(prefix="woden-window-") as profile:
        try:
            driver = PlaywrightDriver(args.browser, "headed", Path(profile), 30.0)
            driver.open("about:blank")
            time.sleep(args.hold)
            tree = {os.getpid(), *(pid for pid, _name in procs.descendants())}
            print_windows("windows as the driver leaves them", tree)
            check = getattr(driver, "window_visible", None)
            if check is not None:
                print(f"driver.window_visible() -> {check()}")
                time.sleep(0.5)
                print_windows("windows after driver.window_visible()", tree)
            else:
                print("driver.window_visible: not present (no fix yet)")
            print(f"foreground window belongs to pid {winwin.foreground_pid()} (browser tree: {sorted(tree - {os.getpid()})[:6]}...)")
            windows = winwin.browser_windows(tree)
            ok = any(window.shown for window in windows)
        finally:
            if driver is not None:
                driver.close()
        time.sleep(2)  # let Windows finish tearing processes down
        after = watched(procs.snapshot())
        left = {pid: name for pid, name in after.items() if pid in tree and pid != os.getpid()}
        print(f"processes of the browser tree left after close: {len(left)}")
        for pid, name in sorted(left.items()):
            print(f"  pid={pid} {name}")
        if left:
            ok = False
    print(f"RESULT: {'a browser window is visible on a monitor' if ok else 'NO visible browser window'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
