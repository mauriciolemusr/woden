"""Manual proof: the real browser driver runs the login flow against a LOCAL fake page. Not part of pytest.

Run:  uv run python scripts/proof_fake_flow.py --mode headless|hidden [--browser msedge]

A tiny HTTP server on 127.0.0.1 (a free port, closed at the end) plays the pages of the flow:
log on form -> Accept page -> verifier page. The real `PlaywrightDriver` and the real
`login.run_flow` drive it in the chosen mode, with a temp profile and a FAKE name and password.
It prints what the server saw (the user agent and `Sec-CH-UA` of the first request, the fake
credential that was typed) and the verifier the flow read. Then it opens a dead local port to show
the text of a real browser error (`login.safe_error_text`).

No E*TRADE URL is opened. No logout URL is called. No secret is read.
"""

import argparse
import http.server
import socketserver
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import parse_qs

from woden_etrade import login, procs
from woden_etrade.browser import PlaywrightDriver
from woden_etrade.deadline import Deadline

FAKE_USER, FAKE_PASSWORD, FAKE_VERIFIER = "fakeuser_01", "fakepass_01", "AB12C"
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
        self._page(ACCEPT if self.path.startswith("/e/t/etws/authorize/accept") else LOGON)

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        form = parse_qs(self.rfile.read(size).decode())
        if self.path == "/e/t/etws/logon":
            Handler.typed = (form.get("USER", [""])[0], form.get("PASSWORD", [""])[0])
            self._page("", 302, [("Location", "/e/t/etws/authorize/accept")])
        else:
            self._page(VERIFIER)

    def log_message(self, *_args) -> None:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", default="msedge")
    ap.add_argument("--mode", choices=("headless", "hidden"), required=True)
    args = ap.parse_args()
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
                verifier = login.run_flow(
                    driver,
                    f"http://127.0.0.1:{port}/e/t/etws/authorize?fake=1",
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
            finally:
                driver.close()
    finally:
        server.shutdown()
        server.server_close()
    left = [name for _pid, name in procs.descendants() if "msedge" in name.lower() or "node" in name.lower()]
    print(f"browser or node processes left: {left}")
    print(f"RESULT: {'flow passed' if ok and not left else 'FLOW FAILED'}")
    return 0 if ok and not left else 1


if __name__ == "__main__":
    sys.exit(main())
