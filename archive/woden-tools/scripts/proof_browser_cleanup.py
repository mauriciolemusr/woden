"""Manual proof that `login` leaves no process behind. Not part of pytest.

Run:  uv run python scripts/proof_browser_cleanup.py [--browser msedge] [--mode headless|hidden]

It starts the Playwright driver the same way `login` does (same class, a temp
profile), opens about:blank headless, and shows the process list before and
after. Two cases, each in its own child process:

  normal    the browser closes through `PlaywrightDriver.close()`
  watchdog  the deadline passes; the same Watchdog and exit function as `login`
            end the browser tree and the child process (exit code 8)

No E*TRADE URL is opened. No secret is read.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from woden_etrade import cli, config, procs
from woden_etrade.browser import PlaywrightDriver
from woden_etrade.deadline import Watchdog

WATCH_NAMES = ("python", "uv", "node", "msedge", "chrome", "chromium", "headless_shell", "woden")


def names_of(rows):
    return {pid: (parent, name) for pid, parent, name in rows}


def watched(rows):
    return {
        pid: (parent, name)
        for pid, (parent, name) in names_of(rows).items()
        if any(w in name.lower() for w in WATCH_NAMES)
    }


def show(title, items):
    print(f"  {title}: {len(items)}")
    for pid, (parent, name) in sorted(items.items()):
        print(f"    pid={pid:<7} ppid={parent:<7} {name}")


def child(case: str, browser: str, profile: str, mode: str) -> int:
    """Runs inside the child process: start the driver, then close or hit the watchdog."""
    driver = PlaywrightDriver(browser, mode, Path(profile), 30.0)
    driver.open("about:blank")
    tree = procs.descendants()
    print(json.dumps({"pid": os.getpid(), "tree": tree}), flush=True)
    if case == "normal":
        driver.close()
        return 0
    # watchdog case: the same Watchdog and exit function as `login`, a forced 4 s deadline
    dog = Watchdog(
        4.0,
        exit_fn=cli._kill_children_and_exit,
        error="login_failed",
        reason="timeout after 4 s",
        exit_code=config.EXIT_LOGIN_FAILURE,
    )
    dog.start()
    threading.Event().wait(60)  # stand-in for a flow that hangs; the watchdog must end it
    return 1


def parent(case: str, browser: str, mode: str) -> bool:
    print(f"\n=== case: {case} ===")
    with tempfile.TemporaryDirectory(prefix="woden-proof-") as profile:
        before = watched(procs.snapshot())
        show("before (all python/uv/node/browser processes)", before)
        run = subprocess.Popen(
            [sys.executable, __file__, "--child", case, "--browser", browser, "--profile", profile, "--mode", mode],
            stdout=subprocess.PIPE,
            text=True,
        )
        first = run.stdout.readline()
        info = json.loads(first)
        print(f"  child python pid={info['pid']}; its tree while the browser is open:")
        for pid, name in info["tree"]:
            print(f"    pid={pid:<7} {name}")
        started = time.monotonic()
        code = run.wait(timeout=90)
        print(f"  child exit code: {code} after {time.monotonic() - started:.1f} s")
        time.sleep(2)  # let Windows finish tearing processes down
        after = watched(procs.snapshot())
        show("after", after)
        run_pids = {info["pid"], *(pid for pid, _ in info["tree"])}
        # from this run: a pid the child listed, or a process whose parent is one of them
        left = {pid: v for pid, v in after.items() if pid in run_pids or v[0] in run_pids}
        print(f"  left from this run: {len(left)}")
        for pid, (ppid, name) in sorted(left.items()):
            print(f"    pid={pid} ppid={ppid} {name}")
        other = {pid: v for pid, v in after.items() if pid not in before and pid not in left}
        if other:
            print(f"  new but not from this run (parent is not in the run tree): {sorted(other)}")
    return not left


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", default="msedge")
    ap.add_argument("--mode", choices=("headless", "hidden"), default="headless")
    ap.add_argument("--child")
    ap.add_argument("--profile")
    args = ap.parse_args()
    if args.child:
        return child(args.child, args.browser, args.profile, args.mode)
    results = {case: parent(case, args.browser, args.mode) for case in ("normal", "watchdog")}
    print("\nRESULT:", ", ".join(f"{k}: {'clean' if v else 'PROCESS LEFT'}" for k, v in results.items()))
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
