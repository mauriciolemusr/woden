"""Manual proof of `woden-etrade secrets push-browser-key` on this PC. Not part of pytest. Windows only.

Run:  uv run python scripts/proof_browser_key.py        (needs the installed Microsoft Edge)

TEMP profiles only, built here with a dummy key A; every command gets an explicit profile, so
`var/browser-profile` is never opened. Real DPAPI, real named pipe (its own name, so that it does
not meet another `secrets serve`), real Edge (headless, through `woden_etrade.browser`), a test web
server on 127.0.0.1. No ssh, no task, no broker, no window.

"pc" is the profile of the sending machine. "server" is a partial copy of it whose wrapped key is
replaced with garbage: what a copy to another machine looks like.

Exit 0 only if every case passes and no form of key A is in any output or file.
"""

import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from woden_etrade import browser, browser_key, procs, secret_pipe

NO_WINDOW_NEW_GROUP = 0x08000200
CLI = [sys.executable, "-I", "-m", "woden_etrade.cli", "secrets"]
COOKIE = "woden_proof"
PIPE = rf"\\.\pipe\proof-browser-key-{os.getpid()}"
KEY_A = os.urandom(32)  # dummy; never printed
# What a machine move needs. Everything else (caches above all) can stay behind.
COPY = (
    "Local State",
    "Default/Network",
    "Default/Local Storage",
    "Default/Session Storage",
    "Default/IndexedDB",
    "Default/WebStorage",
    "Default/Service Worker",
    "Default/Preferences",
    "Default/Secure Preferences",
)
SKIP = ("CacheStorage", "ScriptCache")  # caches inside Service Worker

seen: list[str] = []  # everything any process printed: grepped at the end
failures: list[str] = []
children: list[subprocess.Popen] = []
got: dict[str, str] = {}  # what the test web server received
SET_COOKIE = f"edge-{uuid.uuid4().hex}"
STORAGE = f"storage-{uuid.uuid4().hex}"


def show(text: str) -> None:
    seen.append(text)
    print(text, flush=True)


def expect(ok: bool, what: str) -> None:
    show(f"  {'PASS' if ok else 'FAIL'}: {what}")
    if not ok:
        failures.append(what)


def block(label: str, text: str) -> None:
    seen.append(text)  # grep the raw text, then print it
    for line in text.splitlines():
        print(f"  {label}| {line}", flush=True)


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        headers = [("Content-Type", "text/html")]
        body = "<p>ok</p>"
        if url.path == "/set":  # Edge writes a cookie and a localStorage value itself
            headers.append(("Set-Cookie", f"{COOKIE}={SET_COOKIE}; Max-Age=3600; Path=/"))
            body = f"<script>localStorage.setItem('woden', '{STORAGE}')</script>"
        elif url.path == "/read":
            got["cookie"] = self.headers.get("Cookie") or ""
            body = (
                "<script>var x = new XMLHttpRequest();"
                "x.open('GET', '/storage?v=' + localStorage.getItem('woden'), false); x.send();</script>"
            )
        elif url.path == "/storage":
            got["storage"] = parse_qs(url.query).get("v", [""])[0]
        self.send_response(200)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def edge(profile: Path, url: str):
    """Edge through the repo's own browser module, headless, on `profile`, with `url` open."""
    driver = browser.make_driver("msedge", browser.HEADLESS, profile, 60)
    try:
        driver.open(url)
        yield
    finally:
        driver.close()


def read_page(profile: Path, base: str) -> dict[str, str]:
    got.clear()
    with edge(profile, f"{base}/read"):
        pass
    return dict(got)


def run_cli(env, *args) -> subprocess.CompletedProcess:
    done = subprocess.run(
        [*CLI, *args], env=env, capture_output=True, text=True, timeout=90, creationflags=NO_WINDOW_NEW_GROUP
    )
    block("out", done.stdout)
    block("err", done.stderr)
    show(f"  exit {done.returncode}")
    return done


def local_state(profile: Path) -> dict:
    return json.loads((profile / "Local State").read_text(encoding="utf-8"))


def our_cookie_rows(profile: Path) -> int:
    path = (profile / browser_key.COOKIE_DB).resolve()
    with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("SELECT COUNT(*) FROM cookies WHERE name = ?", (COOKIE,)).fetchone()[0]


def encrypt_our_cookie(profile: Path, value: str) -> None:
    """Put a value that THIS script encrypted (v10, key A) into the cookie row that Edge made."""
    with contextlib.closing(sqlite3.connect(profile / browser_key.COOKIE_DB)) as db, db:
        (host,) = db.execute("SELECT host_key FROM cookies WHERE name = ?", (COOKIE,)).fetchone()
        nonce = os.urandom(12)
        cipher, tag = browser_key._gcm(KEY_A, nonce, hashlib.sha256(host.encode()).digest() + value.encode())
        db.execute(
            "UPDATE cookies SET encrypted_value = ? WHERE name = ?", (b"v10" + nonce + cipher + tag, COOKIE)
        )


def copy_profile(source: Path, target: Path, names) -> list[str]:
    copied = []
    for name in names:
        item = source / name
        if item.is_dir():
            shutil.copytree(item, target / name, ignore=shutil.ignore_patterns(*SKIP))
        elif item.is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target / name)
        else:
            continue
        copied.append(name)
    return copied


def cases(env, folder: Path, base: str) -> None:
    pc, server, control = folder / "pc", folder / "server", folder / "control"

    show("\n1. temp profile with dummy key A; Edge writes one cookie for 127.0.0.1 itself")
    pc.mkdir()
    wrapped = base64.b64encode(browser_key.wrap(KEY_A)).decode()
    (pc / "Local State").write_text(json.dumps({"os_crypt": {"encrypted_key": wrapped}}), encoding="ascii")
    with edge(pc, f"{base}/set"):
        pass
    expect(browser_key.unwrap(browser_key.read_wrapped(pc)) == KEY_A, "Edge kept key A (no app-bound key added)")
    checked, good = browser_key.verify_cookies(pc, KEY_A)
    expect(our_cookie_rows(pc) == 1 and 0 < checked == good, f"our reader decrypts what Edge wrote: {good}/{checked}")

    mine = f"test-{uuid.uuid4().hex}"
    encrypt_our_cookie(pc, mine)
    show("  the cookie value is now one that this script encrypted")

    show("\n2. copy to the 'server' (only the listed items), then break the wrapped key")
    copied = copy_profile(pc, server, COPY)
    show(f"  copied: {', '.join(copied)}")
    show(f"  left behind: {', '.join(sorted(p.name for p in (pc / 'Default').iterdir() if 'Default/' + p.name not in copied))}")
    state = local_state(server)
    state["os_crypt"]["encrypted_key"] = base64.b64encode(b"DPAPI" + os.urandom(230)).decode()
    (server / "Local State").write_text(json.dumps(state), encoding="utf-8")
    done = run_cli(env, "check-browser-key", "--profile", str(server))
    expect(done.returncode == 9 and done.stdout.startswith("key=unreadable cookies_good=0/"), "check: unreadable")

    show("\n3. control: Edge on a copy of the 'server' profile BEFORE the push")
    shutil.copytree(server, control)
    broken = local_state(control)["os_crypt"]["encrypted_key"]
    seen_by_site = read_page(control, base)
    show(f"  server received the cookie: {mine in seen_by_site.get('cookie', '')}")
    show(f"  Edge replaced the unreadable key: {local_state(control)['os_crypt'].get('encrypted_key') != broken}")
    show(f"  cookie rows left after that start: {our_cookie_rows(control)}")
    expect(mine not in seen_by_site.get("cookie", ""), "without the right key the cookie is not sent")

    show("\n4. push key A through `serve` (hidden) and `relay` (the remote command, run by cmd.exe)")
    pc_state = (pc / "Local State").read_bytes()
    serve = subprocess.Popen(
        [*CLI, "serve", "--pipe", PIPE, "--browser-profile", str(server)],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=NO_WINDOW_NEW_GROUP,
    )
    children.append(serve)
    ssh_argv: list[str] = []

    def local_ssh(argv, **kwargs):
        ssh_argv.extend(argv)
        return subprocess.run(["cmd", "/d", "/c", f"{argv[4]} --pipe {PIPE}"], env=env, **kwargs)

    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        code = secret_pipe.push_browser_key(pc, remote_python=sys.executable, run=local_ssh)
    block("push", printed.getvalue())
    out, err = serve.communicate(timeout=60)
    block("serve out", out)
    block("serve err", err)
    seen.append(" ".join(ssh_argv))
    expect(code == 0 and serve.returncode == 0, "push and serve exit 0")
    expect("stored=True proof_ok=True cookies_good=" in printed.getvalue(), "stored and proof verified")
    expect((pc / "Local State").read_bytes() == pc_state, "the 'pc' profile was only read")

    show("\n5. check after the push")
    done = run_cli(env, "check-browser-key", "--profile", str(server))
    counts = done.stdout.strip().rpartition("=")[2].split("/")
    expect(
        done.returncode == 0 and done.stdout.startswith("key=readable") and counts[0] == counts[-1] != "0",
        "check: readable, all sampled cookies good",
    )

    show("\n6. browser level: Edge on the 'server' profile opens the test page")
    got.clear()
    with edge(server, f"{base}/read"):
        in_use = secret_pipe.handle_item(
            json.dumps(
                {"name": "EDGE_PROFILE_KEY", "kind": "browser_key", "nonce": "ab",
                 "value": base64.b64encode(KEY_A).decode()}
            ).encode(),
            browser_profile=server,
        )
        held = [name for name in browser_key.LOCK_FILES if (server / name).exists()]
    show(f"  server received the cookie: {mine in got.get('cookie', '')}")
    show(f"  server received the localStorage value: {got.get('storage') == STORAGE}")
    expect(mine in got.get("cookie", ""), "Edge decrypted the copied cookie and sent it")
    expect(got.get("storage") == STORAGE, "site storage came over with the listed folders")
    show(f"  lock file while Edge ran: {held}; a push then answers: {in_use['error']!r}")
    expect(in_use["stored"] is False and "close Edge" in in_use["error"], "no write while Edge runs on the profile")
    seen.append(json.dumps(in_use))


def key_in_files(folder: Path) -> list[str]:
    forms = (KEY_A, KEY_A.hex().encode(), base64.b64encode(KEY_A).rstrip(b"="))
    hits = []
    for path in folder.rglob("*"):
        if path.is_file() and any(form in path.read_bytes() for form in forms):
            hits.append(str(path.relative_to(folder)))
    return hits


def main() -> int:
    if os.name != "nt":
        print("Windows only")
        return 2
    folder = Path(tempfile.mkdtemp(prefix="woden-browser-key-proof-"))
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    env["WODEN_ETRADE_DPAPI_FILE"] = str(folder / "dpapi_proof.bin")
    env["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"
    os.environ.update(env)  # the in-process calls too
    site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    try:
        cases(env, folder, f"http://127.0.0.1:{site.server_address[1]}")
        show("\n7. after the proof")
        leaked = key_in_files(folder)
        expect(not leaked, f"no file in the temp folder holds key A unwrapped (hits: {leaked})")
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(10)
        procs.kill_descendants()
        site.shutdown()
        for _ in range(20):  # the browser lets go of its files a moment after it ends
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                break
            time.sleep(0.5)

    text64 = base64.b64encode(KEY_A).decode().rstrip("=")
    forms = (KEY_A.decode("latin-1"), repr(KEY_A)[2:-1], KEY_A.hex(), KEY_A.hex().upper(), text64)
    hits = sum(any(form in text for form in forms) for text in seen)
    show(f"\ngrep of all output for key A (raw, escaped, hex, base64): {hits} hit(s)")
    expect(hits == 0, "no form of key A in any output")
    expect(not folder.exists(), "the temp folder is removed")
    show(f"\nRESULT: {'FAIL ' + str(failures) if failures else 'all cases passed'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
