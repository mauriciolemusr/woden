"""Loud store errors. A temp store file and a fake cipher: no real DPAPI, no real store."""

import os
from types import SimpleNamespace

import keyring
import pytest

from woden_etrade import config, dpapi_store, login, secret_pipe, secrets
from woden_etrade.errors import ConfigError

# The real functions, taken before conftest replaces them with an in-memory fake.
REAL_GET, REAL_SET = dpapi_store.get, dpapi_store.set_value
DUMMY = "DUMMYVALUE_dddd2222"


@pytest.fixture
def store_file(monkeypatch, tmp_path):
    path = tmp_path / "dpapi_test.bin"
    monkeypatch.setenv("WODEN_ETRADE_DPAPI_FILE", str(path))
    monkeypatch.setattr(dpapi_store, "get", REAL_GET)
    monkeypatch.setattr(dpapi_store, "set_value", REAL_SET)
    monkeypatch.setattr(dpapi_store, "_protect", lambda data: b"ENC" + data[::-1])
    monkeypatch.setattr(dpapi_store, "_unprotect", lambda data: data[3:][::-1])
    monkeypatch.setattr(dpapi_store, "_REPLACE_RETRY_DELAYS", (0, 0))
    monkeypatch.setattr(keyring, "get_credential", lambda service, user: None)
    monkeypatch.setattr(dpapi_store, "_read_error", None)  # restored after the test
    return path


def denied(data):
    raise OSError("CryptProtectData failed: 5")


def test_path_override_and_default_path(store_file, monkeypatch):
    dpapi_store.set_value("TEST_A", DUMMY)
    assert store_file.exists() and dpapi_store.get("TEST_A") == DUMMY
    monkeypatch.delenv("WODEN_ETRADE_DPAPI_FILE")
    assert dpapi_store.store_path() == dpapi_store._STORE_PATH
    assert dpapi_store._STORE_PATH.parts[-2:] == ("var", "dpapi_fallback.bin")


def test_failed_encrypted_write_raises_and_keeps_the_old_file(store_file, monkeypatch):
    dpapi_store.set_value("TEST_A", "old")
    before = store_file.read_bytes()
    monkeypatch.setattr(dpapi_store, "_protect", denied)
    with pytest.raises(dpapi_store.SecretStoreError, match="write failed: CryptProtectData failed: 5") as caught:
        dpapi_store.set_value("TEST_A", DUMMY)
    assert DUMMY not in str(caught.value) and caught.value.exit_code == config.EXIT_CONFIG
    assert store_file.read_bytes() == before
    answer = secret_pipe.handle_item(f'{{"name":"TEST_A","kind":"secret","value":"{DUMMY}","nonce":"ab"}}'.encode())
    assert answer["stored"] is False and "write failed" in answer["error"] and DUMMY not in answer["error"]


def test_a_held_file_is_retried_then_raises_with_no_temp_file_left(store_file, monkeypatch):
    real_replace, failures = os.replace, [PermissionError("held"), PermissionError("held")]

    def replace(source, target):
        if failures:
            raise failures.pop()
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", replace)
    dpapi_store.set_value("TEST_A", DUMMY)
    assert dpapi_store.get("TEST_A") == DUMMY

    failures.extend(PermissionError("held") for _ in range(3))
    with pytest.raises(dpapi_store.SecretStoreError):
        dpapi_store.set_value("TEST_A", "new")
    assert [p.name for p in store_file.parent.glob("dpapi_test.bin*")] == ["dpapi_test.bin"]


def test_unreadable_store_still_reads_as_none_and_check_says_so(store_file, monkeypatch, capsys):
    dpapi_store.set_value("TEST_A", DUMMY)
    assert secret_pipe.check(["TEST_A"]) == 0

    def refuse(data):
        raise OSError("CryptUnprotectData failed: 5")

    monkeypatch.setattr(dpapi_store, "_unprotect", refuse)
    assert dpapi_store.get("TEST_A") is None and dpapi_store.read_error() == "OSError"
    assert secret_pipe.check(["TEST_A"]) == config.EXIT_CONFIG
    with pytest.raises(dpapi_store.SecretStoreError, match="read failed"):
        dpapi_store.set_value("TEST_B", "x")  # never overwrite a file it cannot open
    out = capsys.readouterr()
    assert out.out.splitlines() == [
        "TEST_A present=True store=dpapi",
        "TEST_A present=False store=unreadable",
    ]
    assert DUMMY not in out.out + out.err


def test_set_value_raises_even_when_the_keyring_write_works(store_file, store, monkeypatch):
    monkeypatch.setattr(dpapi_store, "_protect", denied)
    with pytest.raises(dpapi_store.SecretStoreError):
        secrets.set_value("ETRADE_ACCESS_TOKEN", DUMMY)
    assert store[("woden-etrade", "ETRADE_ACCESS_TOKEN")] == DUMMY  # the keyring write still ran
    assert issubclass(dpapi_store.SecretStoreError, ConfigError)


def test_a_failed_mirror_write_keeps_the_web_credential_and_warns_without_a_value(store_file, monkeypatch, capsys):
    user, password = "DUMMYUSER_eeee3333", "DUMMYPASS_ffff4444"
    credential = SimpleNamespace(username=user, password=password)
    monkeypatch.setattr(keyring, "get_credential", lambda service, name: credential)
    monkeypatch.setattr(dpapi_store, "_protect", denied)
    assert login.web_credential() == (user, password)
    out = capsys.readouterr()
    assert out.out == "" and len(out.err.splitlines()) == 1
    assert login.WEB_MIRROR_FAILED in out.err and "CryptProtectData failed: 5" in out.err
    assert user not in out.err and password not in out.err and not store_file.exists()
