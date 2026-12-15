"""The Edge cookie key: a TEMP profile built here, a dummy key, real DPAPI of the test user.

No test names the real `var/browser-profile`: every call gets a temp folder (or reads nothing).
"""

import base64
import contextlib
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import threading

import pytest

from woden_etrade import browser_key, cli, config, dpapi_store, secret_pipe

pytestmark = pytest.mark.skipif(os.name != "nt", reason="DPAPI, BCrypt and named pipes are Windows only")

HOSTS = ("127.0.0.1", ".example.test", "www.example.test")


def seal(key, host, value=b"dummy-cookie-value", prefix=b"v10"):
    """A cookie value as Edge writes it, database version 24."""
    nonce = os.urandom(12)
    cipher, tag = browser_key._gcm(key, nonce, hashlib.sha256(host.encode()).digest() + value)
    return prefix + nonce + cipher + tag


def build_profile(folder, key, hosts=HOSTS, version=24):
    (folder / "Default" / "Network").mkdir(parents=True)
    state = {
        "os_crypt": {"encrypted_key": base64.b64encode(browser_key.wrap(key)).decode(), "audit_enabled": True},
        "profile": {"info_cache": {"Default": {"name": "Perfil é Ж", "active_time": 1764100000.5}}},
        "big": 13300000000000000,
        "nothing": None,
        "list": [1, "two", {"three": 3.25}],
    }
    (folder / "Local State").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    with contextlib.closing(sqlite3.connect(folder / browser_key.COOKIE_DB)) as db, db:
        db.execute("CREATE TABLE meta(key TEXT, value TEXT)")
        db.execute("INSERT INTO meta VALUES ('version', ?)", (str(version),))
        db.execute("CREATE TABLE cookies(host_key TEXT, name TEXT, encrypted_value BLOB)")
        db.executemany("INSERT INTO cookies VALUES (?, 'n', ?)", [(h, seal(key, h)) for h in hosts])
    return folder


def state_of(profile):
    return json.loads((profile / "Local State").read_text(encoding="utf-8"))


def break_key(profile):
    """What a copy to another machine looks like: a wrapped key that DPAPI cannot open."""
    state = state_of(profile)
    state["os_crypt"]["encrypted_key"] = base64.b64encode(b"DPAPI" + os.urandom(230)).decode()
    (profile / "Local State").write_text(json.dumps(state), encoding="utf-8")
    return profile


def assert_no_key(key, *texts):
    text64 = base64.b64encode(key).decode()
    forms = (key.decode("latin-1"), repr(key)[2:-1], key.hex(), key.hex().upper(), text64.rstrip("="),
             base64.urlsafe_b64encode(key).decode().rstrip("="))
    for text in texts:
        assert not any(form in text for form in forms)


def assert_no_key_on_disk(key, folder):
    for path in folder.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert not any(f in data for f in (key, key.hex().encode(), base64.b64encode(key)))


def request_line(value, name="EDGE_PROFILE_KEY", kind="browser_key"):
    return json.dumps({"name": name, "kind": kind, "value": value, "nonce": "ab12"}).encode()


def fake_ssh(profile):
    """Stands in for `ssh ... relay`: the server's item handler with its own profile."""

    def run(argv, **kwargs):
        answers = [secret_pipe.handle_item(x, browser_profile=profile) for x in secret_pipe.split_lines(kwargs["input"])]
        return subprocess.CompletedProcess(argv, 0, "".join(json.dumps(a) + "\n" for a in answers).encode(), b"")

    return run


def never(*args, **kwargs):
    raise AssertionError("must not be called")


def test_wrap_round_trip_and_the_cipher_known_answer():
    key = os.urandom(32)
    wrapped = browser_key.wrap(key)
    assert wrapped.startswith(b"DPAPI") and key not in wrapped and browser_key.unwrap(wrapped) == key
    for bad in (wrapped[5:], b"DPAPI" + os.urandom(200)):
        with pytest.raises(browser_key.BrowserKeyError):
            browser_key.unwrap(bad)
    # AES-256-GCM, test case 14 of the GCM specification
    cipher, tag = browser_key._gcm(bytes(32), bytes(12), bytes(16))
    assert cipher.hex() == "cea7403d4d606b6e074ec5d3baf39d18"
    assert tag.hex() == "d0d1c8a799996bf0265b98b5d48ab919"
    assert browser_key._gcm(bytes(32), bytes(12), cipher, tag) == bytes(16)
    assert browser_key._gcm(key, bytes(12), cipher, tag) is None


def test_write_wrapped_changes_only_the_cookie_key(tmp_path):
    profile = build_profile(tmp_path / "p", os.urandom(32))
    before = state_of(profile)
    new_key = os.urandom(32)
    browser_key.write_wrapped(profile, browser_key.wrap(new_key))
    after = state_of(profile)
    assert browser_key.unwrap(browser_key.read_wrapped(profile)) == new_key
    assert after["os_crypt"].pop("encrypted_key") != before["os_crypt"].pop("encrypted_key")
    assert after == before
    assert sorted(p.name for p in profile.iterdir()) == ["Default", "Local State"]  # no temp file left
    assert_no_key_on_disk(new_key, profile)


def test_write_wrapped_refuses_while_the_profile_is_in_use(tmp_path):
    profile = build_profile(tmp_path / "p", os.urandom(32))
    wrapped = browser_key.wrap(os.urandom(32))
    before = (profile / "Local State").read_bytes()
    for name in browser_key.LOCK_FILES:
        with open(profile / name, "w"):  # held, as by a running browser
            with pytest.raises(browser_key.BrowserKeyError, match="close Edge"):
                browser_key.write_wrapped(profile, wrapped)
        (profile / name).unlink()
    with open(profile / "Local State", "rb"):  # a sharing violation at the replace
        with pytest.raises(browser_key.BrowserKeyError, match="close Edge"):
            browser_key.write_wrapped(profile, wrapped)
    assert (profile / "Local State").read_bytes() == before and not list(profile.glob("*.tmp"))
    (profile / "lockfile").write_bytes(b"")  # left by a crash: nobody holds it
    browser_key.write_wrapped(profile, wrapped)
    assert browser_key.read_wrapped(profile) == wrapped


def test_app_bound_key_and_v20_cookies_are_refused(tmp_path):
    key = os.urandom(32)
    value = base64.b64encode(key).decode()

    app_bound = build_profile(tmp_path / "a", key)
    state = state_of(app_bound)
    state["os_crypt"]["app_bound_encrypted_key"] = "QVBQQg=="
    (app_bound / "Local State").write_text(json.dumps(state), encoding="utf-8")
    for call in (lambda: browser_key.read_wrapped(app_bound),
                 lambda: browser_key.write_wrapped(app_bound, browser_key.wrap(key))):
        with pytest.raises(browser_key.BrowserKeyError, match="app_bound_encrypted_key"):
            call()

    v20 = build_profile(tmp_path / "v", key)
    with contextlib.closing(sqlite3.connect(v20 / browser_key.COOKIE_DB)) as db, db:
        db.execute("INSERT INTO cookies VALUES ('x', 'n', ?)", (seal(key, "x", prefix=b"v20"),))
    with pytest.raises(browser_key.BrowserKeyError, match="v20"):
        browser_key.verify_cookies(v20, key)
    old = build_profile(tmp_path / "o", key, version=23)
    with pytest.raises(browser_key.BrowserKeyError, match="version 24"):
        browser_key.verify_cookies(old, key)

    for profile, reason in ((app_bound, "app_bound"), (v20, "v20"), (old, "version"), (tmp_path / "none", "no cookie")):
        before = (profile / "Local State").read_bytes() if profile.exists() else None
        answer = secret_pipe.handle_item(request_line(value), browser_profile=profile)
        assert answer["stored"] is False and reason in answer["error"]
        assert before is None or (profile / "Local State").read_bytes() == before
        assert_no_key(key, json.dumps(answer))


def test_verify_cookies_returns_counts_only(tmp_path):
    key = os.urandom(32)
    hosts = [f"h{n}.example.test" for n in range(25)]
    profile = build_profile(tmp_path / "p", key, hosts=hosts)
    database = (profile / browser_key.COOKIE_DB).read_bytes()
    assert browser_key.verify_cookies(profile, key) == (20, 20)  # at most 20
    assert browser_key.verify_cookies(profile, os.urandom(32)) == (20, 0)
    assert browser_key.verify_cookies(profile, None) == (20, 0)
    assert (profile / browser_key.COOKIE_DB).read_bytes() == database  # read only
    # the right key, but the hash of another host in front of the value: not good
    with contextlib.closing(sqlite3.connect(profile / browser_key.COOKIE_DB)) as db, db:
        db.execute("UPDATE cookies SET host_key = 'moved.example.test'")
    assert browser_key.verify_cookies(profile, key) == (20, 0)


def test_push_over_a_real_pipe_stores_the_key_and_shows_no_key(tmp_path, dpapi_fallback, capsys):
    key = os.urandom(32)
    pc = build_profile(tmp_path / "pc", key)
    server = break_key(build_profile(tmp_path / "server", key))
    pc_state = (pc / "Local State").read_bytes()
    name = rf"\\.\pipe\woden-etrade-test-{os.getpid()}-browser"
    served, sent, relayed = [], [], io.StringIO()
    thread = threading.Thread(
        target=lambda: served.append(secret_pipe.serve(name, timeout=20, browser_profile=server))
    )

    def local_ssh(argv, **kwargs):
        sent.append(" ".join(argv))
        with contextlib.redirect_stdout(relayed):  # also takes what `serve` prints meanwhile
            code = secret_pipe.relay(kwargs["input"], name, wait=10)
        return subprocess.CompletedProcess(argv, code, relayed.getvalue().encode(), b"")

    thread.start()
    code = secret_pipe.push_browser_key(pc, start_task=None, run=local_ssh)
    thread.join(20)
    assert code == 0 and served == [0]
    assert secret_pipe.check_browser_key(server) == 0
    out = capsys.readouterr()
    assert out.out.splitlines() == [
        "EDGE_PROFILE_KEY stored=True proof_ok=True cookies_good=3/3",
        "key=readable cookies_good=3/3",
    ]
    assert '"cookies_checked":3,"cookies_good":3' in relayed.getvalue()
    assert (pc / "Local State").read_bytes() == pc_state  # the PC profile is only read
    assert dpapi_fallback == {}  # the key never goes to the secret store
    assert_no_key(key, out.out, out.err, relayed.getvalue(), *sent)
    assert_no_key_on_disk(key, tmp_path)


def test_the_sink_refuses_other_names_kinds_and_values(tmp_path, dpapi_fallback):
    key = os.urandom(32)
    value = base64.b64encode(key).decode()
    profile = build_profile(tmp_path / "p", key)
    before = (profile / "Local State").read_bytes()
    lines = (
        request_line(value, name="ETRADE_WEB_PASSWORD"),  # the browser sink takes one name only
        request_line(value, name="TEST_KEY"),
        request_line(value, kind="secret"),  # the key name is no secret-store name
        request_line(base64.b64encode(key[:16]).decode()),
        request_line(value[:-4] + "!!!!"),
    )
    for line in lines:
        answer = secret_pipe.handle_item(line, browser_profile=profile)
        assert answer["stored"] is False and answer["error"] and "cookies_good" not in answer
        assert_no_key(key, json.dumps(answer))
    assert (profile / "Local State").read_bytes() == before and dpapi_fallback == {}


def test_push_fails_when_the_key_does_not_read_the_server_cookies(tmp_path, capsys):
    key = os.urandom(32)
    pc = build_profile(tmp_path / "pc", key)
    other = build_profile(tmp_path / "other", os.urandom(32))  # not a copy of the PC profile
    assert secret_pipe.push_browser_key(pc, run=fake_ssh(other)) == config.EXIT_CONFIG
    out = capsys.readouterr()
    assert out.out.strip() == "EDGE_PROFILE_KEY stored=True proof_ok=True cookies_good=0/3"
    assert_no_key(key, out.out, out.err)


def test_dry_run_reads_nothing_and_connects_to_nothing(monkeypatch, capsys):
    for target, attribute in (
        (browser_key, "read_wrapped"),
        (browser_key, "cookie_sample"),
        (dpapi_store, "_unprotect"),
        (secret_pipe, "default_profile"),
        (subprocess, "Popen"),
    ):
        monkeypatch.setattr(target, attribute, never)
    assert cli.main(["secrets", "push-browser-key", "--dry-run", "--start-task", "Woden-SecretPut"]) == 0
    out = capsys.readouterr()
    assert out.out == "EDGE_PROFILE_KEY\n" and out.err == ""


def test_check_browser_key_says_unreadable_then_readable(tmp_path, capsys):
    key = os.urandom(32)
    profile = break_key(build_profile(tmp_path / "p", key))
    argv = ["secrets", "check-browser-key", "--profile", str(profile)]
    assert cli.main(argv) == config.EXIT_CONFIG
    first = capsys.readouterr()
    assert first.out == "key=unreadable cookies_good=0/3\n" and "DPAPI cannot unwrap" in first.err
    browser_key.write_wrapped(profile, browser_key.wrap(key))
    assert cli.main(argv) == 0
    second = capsys.readouterr()
    assert second.out == "key=readable cookies_good=3/3\n"
    assert_no_key(key, first.out, first.err, second.out, second.err)
