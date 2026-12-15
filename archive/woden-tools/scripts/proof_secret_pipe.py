"""Manual proof of `woden-etrade secrets` on this PC. Not part of pytest. Windows only.

Run:  uv run python scripts/proof_secret_pipe.py

Real named pipe (the default name), real DPAPI, a store file in a new temp folder, dummy TEST_
items only. Every child gets WODEN_ETRADE_DPAPI_FILE (the temp store) and the null keyring
backend, so nothing can reach the real store or the Windows Credential Manager. No ssh, no
task, no broker, no window. Run it when no other `secrets serve` runs on this PC.

Exit 0 only if every case passes and no dummy value is in any output.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from woden_etrade import secret_pipe

NO_WINDOW_NEW_GROUP = 0x08000200
CLI = [sys.executable, "-I", "-m", "woden_etrade.cli", "secrets"]
NAMES = ("TEST_A", "TEST_B", "TEST_C", "TEST_D", "TEST_E", "TEST_PUSH")
DUMMY = {name: f"dummy-{uuid.uuid4().hex}" for name in NAMES}

seen: list[str] = []  # everything any process printed: grepped at the end
failures: list[str] = []
children: list[subprocess.Popen] = []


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


def start_serve(env, *extra) -> subprocess.Popen:
    process = subprocess.Popen(
        [*CLI, "serve", *extra],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=NO_WINDOW_NEW_GROUP,
    )
    children.append(process)
    return process


def end_serve(process: subprocess.Popen) -> int:
    out, err = process.communicate(timeout=60)
    block("serve out", out)
    block("serve err", err)
    show(f"  serve exit {process.returncode}")
    return process.returncode


def request(folder: Path, *names) -> Path:
    path = folder / f"request-{'-'.join(names)}.jsonl"
    lines = [{"name": n, "kind": "secret", "value": DUMMY[n], "nonce": uuid.uuid4().hex} for n in names]
    path.write_text("".join(json.dumps(x) + "\n" for x in [*lines, {"done": True}]), encoding="ascii")
    return path


def run_relay(env, request_file: Path, *extra) -> subprocess.CompletedProcess:
    with open(request_file, "rb") as stdin:
        done = subprocess.run(
            [*CLI, "relay", *extra],
            env=env,
            stdin=stdin,
            capture_output=True,
            text=True,
            timeout=90,
            creationflags=NO_WINDOW_NEW_GROUP,
        )
    block("relay out", done.stdout)
    block("relay err", done.stderr)
    show(f"  relay exit {done.returncode}")
    return done


def run_check(env, *names) -> str:
    done = subprocess.run(
        [*CLI, "check", "--names", *names],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=NO_WINDOW_NEW_GROUP,
    )
    block("check out", done.stdout)
    block("check err", done.stderr)
    show(f"  check exit {done.returncode}")
    return done.stdout


def pipes() -> list[str]:
    return [p for p in os.listdir("\\\\.\\pipe\\") if p.startswith("woden-etrade")]


def cases(env, folder: Path, store: Path) -> None:
    show("\n1. round trip: serve (hidden), two TEST_ items through relay, stdin from a file")
    expect(pipes() == [], "no woden-etrade pipe before the proof")
    server = start_serve(env)
    file = request(folder, "TEST_A", "TEST_B")
    done = run_relay(env, file)
    expect(end_serve(server) == 0 and done.returncode == 0, "serve and relay exit 0")
    nonces = {x["name"]: x["nonce"] for x in map(json.loads, file.read_text().splitlines()[:-1])}
    answers = {a["name"]: a for a in map(json.loads, done.stdout.splitlines())}
    expect(
        all(
            answers.get(n, {}).get("stored") is True
            and answers[n]["proof"] == secret_pipe.proof_of(nonces[n], DUMMY[n])
            for n in ("TEST_A", "TEST_B")
        ),
        "both items stored=true and both proofs match the sent value",
    )
    out = run_check(env, "TEST_A", "TEST_B")
    expect(out.count("present=True store=dpapi") == 2, "check: both present in the temp DPAPI store")
    blob = store.read_bytes()
    show(f"  temp store file: {len(blob)} bytes")
    expect(not any(v.encode() in blob for v in DUMMY.values()), "the store file holds no clear value (DPAPI)")

    show("\n2. push (test item) -> the exact remote command, run by cmd.exe in place of ssh")

    ssh_argv: list[str] = []

    def local_ssh(argv, **kwargs):
        ssh_argv.extend(argv)
        return subprocess.run(["cmd", "/d", "/c", argv[4]], env=env, **kwargs)

    server = start_serve(env)
    captured = folder / "push.txt"
    real_out, real_err = sys.stdout, sys.stderr
    with open(captured, "w", encoding="utf-8") as sink:
        sys.stdout = sys.stderr = sink
        try:
            code = secret_pipe.push(
                remote_python=sys.executable, test_items=[f"TEST_PUSH={DUMMY['TEST_PUSH']}"], run=local_ssh
            )
        finally:
            sys.stdout, sys.stderr = real_out, real_err
    block("push", captured.read_text(encoding="utf-8"))
    expect(ssh_argv[:3] == ["ssh", "-o", "BatchMode=yes"], "push calls ssh with BatchMode")
    expect(DUMMY["TEST_PUSH"] not in " ".join(ssh_argv), "no value on the command line")
    expect(end_serve(server) == 0 and code == 0, "push and serve exit 0")
    expect("TEST_PUSH stored=True proof_ok=True" in captured.read_text(), "push verified the proof")

    show("\n3. a second client while the first one holds the pipe")
    server = start_serve(env)
    first = secret_pipe.connect(secret_pipe.PIPE_NAME, 20)
    try:
        owner, dacl = secret_pipe.pipe_security(first)
        me = secret_pipe.current_user_sid()
        show(f"  pipe owner={'<current user>' if owner == me else '<OTHER>'} dacl={dacl.replace(me, '<current user>')}")
        expect(owner == me and dacl.count("(") == 1 and me in dacl, "one access entry: the current user only")
        done = run_relay(env, request(folder, "TEST_D"), "--wait", "3")
        expect(done.returncode == 3 and "busy" in done.stderr, "the second client is refused: pipe busy")
        secret_pipe.write_pipe(first, request(folder, "TEST_C").read_bytes())
        got = secret_pipe.read_message(first, 20) or []
        block("first client", b"\n".join(got).decode())
    finally:
        secret_pipe.close_pipe(first)
    expect(end_serve(server) == 0, "the first client is served")
    out = run_check(env, "TEST_C", "TEST_D")
    expect("TEST_C present=True" in out and "TEST_D present=False" in out, "only the first client's item is stored")

    show("\n4. squat on the SAME name before serve starts")
    squatter = secret_pipe.create_server(secret_pipe.PIPE_NAME)
    try:
        server = start_serve(env, "--timeout", "5")
        out, err = server.communicate(timeout=60)
        block("serve out", out)
        block("serve err", err)
        show(f"  serve exit {server.returncode}")
        expect(server.returncode == 9 and "already taken" in err, "serve refuses: the name is taken")
    finally:
        secret_pipe.close_pipe(squatter)

    show("\n5. squat on a DIFFERENT name")
    squatter = secret_pipe.create_server(secret_pipe.PIPE_NAME + "-squat")
    try:
        server = start_serve(env)
        done = run_relay(env, request(folder, "TEST_E"))
        expect(end_serve(server) == 0 and done.returncode == 0, "the real round trip is not affected")
        try:
            secret_pipe.wait_client(squatter, 0.5)
            reached = True
        except TimeoutError:
            reached = False
        expect(not reached, "nobody connected to the squatter")
    finally:
        secret_pipe.close_pipe(squatter)

    show("\n6. no client: serve times out")
    server = start_serve(env, "--timeout", "2")
    expect(end_serve(server) == 3, "serve exit 3")

    show("\n7. after the proof")
    show(f"  woden-etrade pipes: {pipes()}")
    expect(pipes() == [], "the pipe is gone")


def main() -> int:
    if os.name != "nt":
        print("Windows only")
        return 2
    folder = Path(tempfile.mkdtemp(prefix="woden-pipe-proof-"))
    store = folder / "dpapi_proof.bin"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    env["WODEN_ETRADE_DPAPI_FILE"] = str(store)
    env["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"
    os.environ.update(env)  # the in-process push too
    real_store = Path(__file__).resolve().parents[1] / "var" / "dpapi_fallback.bin"
    before = real_store.stat().st_mtime_ns if real_store.exists() else None
    try:
        backend = subprocess.run(
            [sys.executable, "-I", "-c", "import keyring; print(type(keyring.get_keyring()).__module__)"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=NO_WINDOW_NEW_GROUP,
        ).stdout.strip()
        show(f"child keyring backend: {backend}")
        if backend != "keyring.backends.null":
            show("FAIL: the children do not use the null keyring: stop")
            return 1
        cases(env, folder, store)
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(10)
        shutil.rmtree(folder, ignore_errors=True)

    leaked = [name for name, value in DUMMY.items() if any(value in text for text in seen)]
    show(f"\ngrep of all output for the {len(DUMMY)} dummy values: {len(leaked)} hit(s)")
    expect(not leaked, "no dummy value in any output")
    after = real_store.stat().st_mtime_ns if real_store.exists() else None
    expect(before == after, "the store file of this checkout was not touched")
    expect(not folder.exists(), "the temp folder is removed")
    show(f"\nRESULT: {'FAIL ' + str(failures) if failures else 'all cases passed'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
