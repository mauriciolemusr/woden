"""Manual proof: the real browser driver runs the login flow against a LOCAL fake page. Not part of pytest.

Run:  uv run python scripts/proof_fake_flow.py --mode headless|hidden [--browser msedge] [--twofa|--twofa-wrong]

A tiny HTTP server on 127.0.0.1 (a free port, closed at the end) plays the pages of the flow:
log on form -> Accept page -> verifier page. The real `PlaywrightDriver` and the real
`login.run_flow` drive it in the chosen mode, with a temp profile and a FAKE name and password.
It prints what the server saw (the user agent and `Sec-CH-UA` of the first request, the fake
credential that was typed) and the verifier the flow read. Then it opens a dead local port to show
the text of a real browser error (`login.safe_error_text`).

--twofa adds the SMS code step: identity page with "Send code" -> code page with a code field, a
"Resend code" link, a "save this device" choice (set to No here) and "Submit". After "Send code"
the fake human writes the code file with `python -m woden_etrade.sms_code put` (FAKE digits). A
stale code file is there before the run. The site takes the right code one time only.
--twofa-wrong: the human writes a wrong code. The run must fail with one submit.

No E*TRADE URL is opened. No logout URL is called. No secret is read.
"""

import argparse
import http.server
import socketserver
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import parse_qs

from woden_etrade import login, procs
from woden_etrade.browser import PlaywrightDriver
from woden_etrade.deadline import Deadline
from woden_etrade.errors import LoginFailed

FAKE_USER, FAKE_PASSWORD, FAKE_VERIFIER = "fakeuser_01", "fakepass_01", "AB12C"
FAKE_CODE, WRONG_CODE, STALE_CODE = "482913", "111111", "999999"
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
IDENTITY = (
    "<html><body><h1>Help us confirm your identity</h1><p>We send a text message to ***-1234.</p>"
    "<form method='post' action='/e/t/etws/send'><button type='submit'>Send code</button></form></body></html>"
)
CODE_PAGE = (
    "<html><body><form method='post' action='/e/t/etws/code'>%s"
    "<label for='c'>Verification code</label><input id='c' name='otpCode' type='text'>"
    "<a href='/e/t/etws/resend'>Resend code</a><p>Would you like to save this device?</p>"
    "<label><input type='radio' name='saveDevice' value='yes'> Yes, save this device.</label>"
    "<label><input type='radio' name='saveDevice' value='no' checked> No.</label>"
    "<input type='submit' value='Submit'></form></body></html>"
)
LOGON = (
    "<html><head><title>Log on</title></head><body><form method='post' action='/e/t/etws/logon'>"
    "<input name='USER'><input name='PASSWORD' type='password'>"
    "<input id='logon_button' type='submit' value='Log on'></form></body></html>"
)
ACCEPT = (
    "<html><body><h1>Authorize</h1><form method='post' action='/e/t/etws/accept'>"
    "<input type='submit' value='Accept'></form></body></html>"
)
VERIFIER = f"<html><body><h1>Your code</h1><input id='verifierCode' type='text' readonly value='{FAKE_VERIFIER}'></body></html>"


class Handler(http.server.BaseHTTPRequestHandler):
    seen: dict = {}
    typed: tuple = ()
    twofa = False
    human = None  # called one time per "Send code" click
    sends = 0
    resends = 0
    code_posts: list = []  # (code, save choice) per submit of the code page
    code_used = False

    def _page(self, body: str, code: int = 200, headers=()) -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if not Handler.seen:
            Handler.seen = {
                key.lower(): value
                for key, value in self.headers.items()
                if key.lower() in ("user-agent", "sec-ch-ua", "sec-ch-ua-platform")
            }
        if self.path.startswith("/e/t/etws/resend"):
            Handler.resends += 1
        if self.path.startswith("/e/t/etws/authorize/identity"):
            self._page(IDENTITY)
        else:
            self._page(ACCEPT if self.path.startswith("/e/t/etws/authorize/accept") else LOGON)

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        form = parse_qs(self.rfile.read(size).decode())
        if self.path == "/e/t/etws/logon":
            Handler.typed = (form.get("USER", [""])[0], form.get("PASSWORD", [""])[0])
            after = "identity" if Handler.twofa else "accept"
            self._page("", 302, [("Location", f"/e/t/etws/authorize/{after}")])
        elif self.path == "/e/t/etws/send":
            Handler.sends += 1
            threading.Timer(1.0, Handler.human).start()  # the SMS arrives, the human replies
            self._page(CODE_PAGE % "")
        elif self.path == "/e/t/etws/code":
            code = form.get("otpCode", [""])[0]
            Handler.code_posts.append((code, form.get("saveDevice", [""])[0]))
            if code == FAKE_CODE and not Handler.code_used:
                Handler.code_used = True
                self._page("", 302, [("Location", "/e/t/etws/authorize/accept")])
            else:
                self._page(CODE_PAGE % "<p>The verification code is incorrect.</p>")
        else:
            self._page(VERIFIER)

    def log_message(self, *_args) -> None:
        pass


def write_code(code_file: Path, code: str) -> None:
    """The fake human: the real helper, the code on stdin only."""
    subprocess.run(
        [sys.executable, "-m", "woden_etrade.sms_code", "put", "--file", str(code_file)],
        input=code, text=True, check=True, creationflags=CREATE_NO_WINDOW,
    )


def twofa_proof(args, driver, trace: "login.Trace", url: str, folder: Path) -> bool:
    """The SMS code step against the fake site. `folder` is a temp folder."""
    wrong = args.twofa_wrong
    code_file = folder / "sms-code.txt"
    code = WRONG_CODE if wrong else FAKE_CODE
    write_code(code_file, STALE_CODE)  # left over from an earlier day: never typed
    Handler.human = lambda: write_code(code_file, code)
    verifier = reason = None
    try:
        verifier = login.run_flow(
            driver, url, FAKE_USER, FAKE_PASSWORD,
            headed=False, deadline=Deadline(90), trace=trace, code_file=code_file,
        )
    except LoginFailed as error:
        reason = error.reason
        driver.save_debug(folder / "debug", trace)
    notes = "".join(p.read_text(encoding="utf-8") for p in (folder / "debug").glob("*.txt"))
    shots = list((folder / "debug").glob("*.png"))
    clean = not any(code in text for text in (str(trace.steps), str(reason), notes, str(trace.warnings)))
    print(f"mode={args.mode} steps={trace.steps}")
    print(f"send code clicks={Handler.sends} resend requests={Handler.resends} code submits={len(Handler.code_posts)}")
    print(f"typed code is the one the human wrote: {[c for c, _ in Handler.code_posts] == [code]}")
    print(f"save this device sent as: {[save for _, save in Handler.code_posts]}")
    print(f"code file gone: {not code_file.exists()}; code absent from steps, reason, warnings and note: {clean}")
    common = (
        Handler.sends == 1 and Handler.resends == 0 and Handler.code_posts == [(code, "yes")]
        and not code_file.exists() and clean and not shots and not trace.warnings
    )
    if not wrong:
        print(f"verifier read={verifier} (expected {FAKE_VERIFIER}); failure reason: {reason}")
        return common and verifier == FAKE_VERIFIER
    print(f"failure reason: {reason}")
    print(f"debug note: {[line for line in notes.splitlines() if line.startswith('screenshot')]}; png files={len(shots)}")
    return common and verifier is None and reason == login.TWOFA_STILL_SHOWN


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", default="msedge")
    ap.add_argument("--mode", choices=("headless", "hidden"), required=True)
    twofa = ap.add_mutually_exclusive_group()
    twofa.add_argument("--twofa", action="store_true", help="the SMS code step with the right code")
    twofa.add_argument("--twofa-wrong", action="store_true", help="a wrong code: one submit, then fail")
    args = ap.parse_args()
    Handler.twofa = args.twofa or args.twofa_wrong
    server = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ok = False
    try:
        with tempfile.TemporaryDirectory(prefix="woden-fake-") as profile:
            driver = PlaywrightDriver(args.browser, args.mode, Path(profile), 30.0)
            trace = login.Trace()
            trace.started(args.mode)
            try:
                url = f"http://127.0.0.1:{port}/e/t/etws/authorize?fake=1"
                if Handler.twofa:
                    with tempfile.TemporaryDirectory(prefix="woden-code-") as folder:
                        ok = twofa_proof(args, driver, trace, url, Path(folder))
                else:
                    ok = plain_proof(args, driver, trace, url)
            finally:
                driver.close()
    finally:
        server.shutdown()
        server.server_close()
    left = [name for _pid, name in procs.descendants() if "msedge" in name.lower() or "node" in name.lower()]
    print(f"browser or node processes left: {left}")
    passed = "wrong code refused as designed" if args.twofa_wrong else "flow passed"
    print(f"RESULT: {passed if ok and not left else 'FLOW FAILED'}")
    return 0 if ok and not left else 1


def plain_proof(args, driver, trace: "login.Trace", url: str) -> bool:
    verifier = login.run_flow(
        driver,
        url,
        FAKE_USER,
        FAKE_PASSWORD,
        headed=False,
        deadline=Deadline(60),
        trace=trace,
    )
    print(f"mode={args.mode} steps={trace.steps}")
    print(f"verifier read={verifier} (expected {FAKE_VERIFIER})")
    print(f"server saw the credential typed: {Handler.typed == (FAKE_USER, FAKE_PASSWORD)}")
    print(f"first request headers: {Handler.seen}")
    ok = verifier == FAKE_VERIFIER and Handler.typed == (FAKE_USER, FAKE_PASSWORD)
    ok = ok and "Headless" not in Handler.seen.get("user-agent", "")
    try:
        driver.open("http://127.0.0.1:9/dead?key=KEYVAL&token=TOKVAL")
    except Exception as error:
        print(f"dead port, safe error text: {login.safe_error_text(error)}")
    return ok


if __name__ == "__main__":
    sys.exit(main())
