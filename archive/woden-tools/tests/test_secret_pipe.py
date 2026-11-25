"""`woden-etrade secrets`: protocol, names, proofs and the pipe. Dummy values, fake stores only.

The store is the in-memory DPAPI fake of conftest. keyring.get_credential is faked here: no
test may reach the real Credential Manager.
"""

import json
import os
import subprocess
import threading
from types import SimpleNamespace

import keyring
import pytest

from woden_etrade import cli, config, dpapi_store, login, secret_pipe, secrets

DUMMY = "DUMMYVALUE_aaaa1111"
WEB_USER, WEB_PASS = "WEBUSER_FAKE_bbbb", "WEBPASS_FAKE_cccc"
needs_windows = pytest.mark.skipif(os.name != "nt", reason="named pipes are Windows only")


@pytest.fixture(autouse=True)
def fake_web_credential(monkeypatch):
    credential = SimpleNamespace(username=WEB_USER, password=WEB_PASS)
    monkeypatch.setattr(keyring, "get_credential", lambda service, user: credential)


def request_line(name, value=DUMMY, kind="secret", nonce="ab12"):
    return json.dumps({"name": name, "kind": kind, "value": value, "nonce": nonce}).encode()


def pipe_name(tag):
    return rf"\\.\pipe\woden-etrade-test-{os.getpid()}-{tag}"


class FakeSsh:
    """Stands in for `ssh ... relay`: runs the server's item handler on the bytes sent."""

    def __init__(self, reply=None):
        self.calls = []
        self.reply = reply or secret_pipe.handle_item

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        answers = [self.reply(line) for line in secret_pipe.split_lines(kwargs["input"])]
        out = "".join(json.dumps(a) + "\r\n" for a in answers).encode()
        return subprocess.CompletedProcess(argv, 0, out, b"")


def test_push_round_trip_stores_the_four_values_and_prints_none(dpapi_fallback, store, capsys):
    ssh = FakeSsh()
    assert secret_pipe.push(start_task="Woden-SecretPut", run=ssh) == 0
    assert set(dpapi_fallback) >= set(secret_pipe.STATIC_NAMES)
    assert dpapi_fallback["ETRADE_WEB_PASSWORD"] == WEB_PASS
    out = capsys.readouterr()
    assert out.out.splitlines() == [f"{n} stored=True proof_ok=True" for n in secret_pipe.STATIC_NAMES]
    argv, kwargs = ssh.calls[0]
    assert argv[:4] == ["ssh", "-o", "BatchMode=yes", "mauricio-server"]
    assert argv[4].endswith("-I -m woden_etrade.cli secrets relay --start-task Woden-SecretPut")
    assert kwargs["creationflags"] == (0x08000200 if os.name == "nt" else 0)
    values = [*store.values(), WEB_USER, WEB_PASS]
    assert not any(value in " ".join(argv) + out.out + out.err for value in values)


def test_refused_names_and_kinds_store_nothing(dpapi_fallback):
    refused = [
        request_line("PATH"),
        request_line("ETRADE_ACCESS_TOKEN"),  # needs --allow-token
        request_line("TEST_A", kind="cookie_key"),  # no such sink yet
        request_line("TEST_A b"),
        request_line("TEST_A", value=""),
        b"not json " + DUMMY.encode(),
    ]
    for line in refused:
        answer = secret_pipe.handle_item(line)
        assert answer["stored"] is False and answer["error"] and DUMMY not in json.dumps(answer)
    assert dpapi_fallback == {}
    assert secret_pipe.handle_item(request_line("ETRADE_ACCESS_TOKEN"), allow_token=True)["stored"]


def test_proof_fails_when_the_value_changed(monkeypatch, capsys):
    monkeypatch.setattr(dpapi_store, "get", lambda name: "SOMETHING_ELSE")
    assert secret_pipe.push(test_items=[f"TEST_A={DUMMY}"], run=FakeSsh()) == config.EXIT_CONFIG
    assert "TEST_A stored=False proof_ok=False" in capsys.readouterr().out

    def liar(line):  # says "stored" but proves another value
        nonce = json.loads(line)["nonce"]
        return {"name": "TEST_A", "stored": True, "proof": secret_pipe.proof_of(nonce, "x"), "error": ""}

    assert secret_pipe.push(test_items=[f"TEST_A={DUMMY}"], run=FakeSsh(liar)) == config.EXIT_CONFIG
    out = capsys.readouterr()
    assert "TEST_A stored=True proof_ok=False" in out.out and DUMMY not in out.out + out.err


@needs_windows
def test_serve_and_relay_over_a_real_pipe_with_one_client(dpapi_fallback, capsys):
    name = pipe_name("trip")
    result = []
    server = threading.Thread(target=lambda: result.append(secret_pipe.serve(name, timeout=20)))
    server.start()
    first = secret_pipe.connect(name, 10)
    try:
        owner, dacl = secret_pipe.pipe_security(first)
        me = secret_pipe.current_user_sid()
        assert owner == me and dacl.count("(") == 1 and dacl.endswith(f";;;{me})")
        with pytest.raises(TimeoutError, match="busy"):
            secret_pipe.connect(name, 0.2)  # a second client
        secret_pipe.write_pipe(first, request_line("TEST_A") + b'\n{"done":true}\n')
        answers = [json.loads(line) for line in secret_pipe.read_message(first, 10)]
    finally:
        secret_pipe.close_pipe(first)
    server.join(20)
    assert result == [0] and dpapi_fallback == {"TEST_A": DUMMY}
    assert answers[0]["proof"] == secret_pipe.proof_of("ab12", DUMMY)

    server = threading.Thread(target=lambda: result.append(secret_pipe.serve(name, timeout=20)))
    server.start()
    data = b"\xef\xbb\xbf" + request_line("TEST_B") + b'\r\n{"done":true}'  # BOM, CRLF, no last newline
    assert secret_pipe.relay(data, name, wait=10) == 0
    server.join(20)
    assert dpapi_fallback["TEST_B"] == DUMMY
    out = capsys.readouterr()
    assert DUMMY not in out.out + out.err


@needs_windows
def test_serve_timeout_taken_name_and_half_a_request(dpapi_fallback):
    name = pipe_name("edge")
    assert secret_pipe.serve(name, timeout=0.2) == 3
    with pytest.raises(TimeoutError, match="not there"):
        secret_pipe.connect(name, 0)  # the pipe is gone

    squatter = secret_pipe.create_server(name)
    try:
        with pytest.raises(secret_pipe.PipeError, match="already taken"):
            secret_pipe.serve(name, timeout=0.2)
    finally:
        secret_pipe.close_pipe(squatter)

    result = []
    server = threading.Thread(target=lambda: result.append(secret_pipe.serve(name, timeout=20)))
    server.start()
    client = secret_pipe.connect(name, 10)
    secret_pipe.write_pipe(client, request_line("TEST_A") + b"\n")  # no done line
    secret_pipe.close_pipe(client)
    server.join(20)
    assert result == [config.EXIT_CONFIG] and dpapi_fallback == {}


def test_relay_sends_nothing_without_a_done_line(monkeypatch, capsys):
    def never(*args, **kwargs):
        raise AssertionError("no task and no pipe for a cut input")

    monkeypatch.setattr(secret_pipe, "connect", never)
    monkeypatch.setattr(secret_pipe, "_start_task", never)
    assert secret_pipe.relay(request_line("TEST_A") + b"\n", start_task="T") == config.EXIT_USAGE
    assert DUMMY not in "".join(capsys.readouterr())


def test_start_task_runs_schtasks_and_a_failure_is_loud():
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, len(calls) - 1, b"", b"")  # exit 0, then 1

    secret_pipe._start_task("Woden-SecretPut", run=run)
    assert calls[0] == ["schtasks", "/run", "/tn", "Woden-SecretPut"]
    with pytest.raises(secret_pipe.ConfigError, match="exit 1"):
        secret_pipe._start_task("Woden-SecretPut", run=run)


def test_check_prints_presence_and_no_value(dpapi_fallback, store, capsys):
    dpapi_fallback["ETRADE_WEB_USERNAME"] = DUMMY
    code = cli.main(["secrets", "check"])
    out = capsys.readouterr()
    assert code == config.EXIT_CONFIG  # no token stored
    assert out.out.splitlines() == [
        "ETRADE_CONSUMER_KEY present=True store=keyring",
        "ETRADE_CONSUMER_SECRET present=True store=keyring",
        "ETRADE_WEB_USERNAME present=True store=dpapi",
        "ETRADE_WEB_PASSWORD present=True store=keyring",
        "ETRADE_ACCESS_TOKEN present=False store=none",
    ]
    for value in [DUMMY, WEB_USER, WEB_PASS, *store.values()]:
        assert value not in out.out + out.err


def test_dry_run_reads_no_secret_and_opens_no_connection(monkeypatch, capsys):
    def never(*args, **kwargs):
        raise AssertionError("dry run must not read or connect")

    for target, attribute in (
        (secrets, "get_value"),
        (login, "web_credential"),
        (dpapi_store, "get"),
        (keyring, "get_password"),
        (keyring, "get_credential"),
        (subprocess, "Popen"),
    ):
        monkeypatch.setattr(target, attribute, never)
    assert cli.main(["secrets", "push", "--dry-run"]) == 0
    assert capsys.readouterr().out.split() == list(secret_pipe.STATIC_NAMES)


def test_test_items_read_no_real_secret_and_bad_input_stops_before_ssh(monkeypatch, capsys):
    def never(*args, **kwargs):
        raise AssertionError("must not be called")

    monkeypatch.setattr(secrets, "get_value", never)
    monkeypatch.setattr(login, "web_credential", never)
    assert secret_pipe.push(test_items=["TEST_X=dummy"], run=FakeSsh()) == 0
    # a real name as a test item, a bad option: refused, and the text is not echoed
    assert cli.main(["secrets", "push", "--test-item", f"ETRADE_CONSUMER_KEY={DUMMY}"]) == config.EXIT_USAGE
    for bad in ({"host": "-oProxyCommand=x"}, {"start_task": "a & b"}, {"names": ["ETRADE_ACCESS_TOKEN"]}):
        with pytest.raises(secret_pipe.UsageError):
            secret_pipe.push(**bad, run=never)
    monkeypatch.setattr(secrets, "get_value", lambda name: None)
    with pytest.raises(secret_pipe.ConfigError, match="nothing sent"):
        secret_pipe.push(names=["ETRADE_CONSUMER_KEY"], run=never)
    assert DUMMY not in "".join(capsys.readouterr())


def test_push_starts_the_system_ssh_by_full_path(monkeypatch, tmp_path, capsys):
    assert secret_pipe.SSH == r"C:\Windows\System32\OpenSSH\ssh.exe"
    assert r"\Users\you\Documents" in secret_pipe.DEFAULT_REMOTE_PYTHON
    fake, ssh = tmp_path / "ssh.exe", FakeSsh()
    fake.write_bytes(b"")
    monkeypatch.setattr(secret_pipe, "SSH", str(fake))
    monkeypatch.setattr(subprocess, "run", ssh)  # the default `run` of push ends here
    assert secret_pipe.push(test_items=[f"TEST_A={DUMMY}"]) == 0
    assert ssh.calls[0][0][:3] == [str(fake), "-o", "BatchMode=yes"]

    monkeypatch.setattr(secret_pipe, "SSH", str(tmp_path / "gone" / "ssh.exe"))
    assert cli.main(["secrets", "push", "--test-item", f"TEST_A={DUMMY}"]) == config.EXIT_CONFIG
    out = capsys.readouterr()
    assert "ssh not found" in out.err and "nothing sent" in out.err and DUMMY not in out.out + out.err
    assert len(ssh.calls) == 1  # no second start
