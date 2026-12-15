"""Signing, token expiry model, token store, OAuth flow, renew."""

from datetime import datetime, timedelta, timezone

import keyring
import pytest
from keyring.errors import KeyringError

from woden_etrade import clock, oauth, signing, tokens
from woden_etrade.errors import LoginNeeded, Unavailable

from conftest import (
    FAKE_CONSUMER_KEY,
    FAKE_TOKEN,
    FAKE_TOKEN_SECRET,
    START,
    R,
    err_json,
    put_token,
    stored_token_json,
    text,
)


def test_signature_matches_etrade_published_vector():
    headers = signing.sign_headers(
        "https://api.etrade.com/v1/accounts/list",
        consumer_key="c5bb4dcb7bd6826c7c4340df3f791188",
        consumer_secret="7d30246211192cda43ede3abd9b393b9",
        token="VbiNYl63EejjlKdQM6FeENzcnrLACrZ2JYD6NQROfVI=",
        token_secret="XCF9RzyQr4UEPloA+WlC06BnTfYC1P0Fwr3GUw/B0Es=",
        nonce="0bba225a40d1bbac2430aa0c6163ce44",
        timestamp="1344885636",
        include_version=False,  # the published vector has no oauth_version
    )
    assert 'oauth_signature="UOnPVdzExTAgHkcGWLLfeTaaMSM%3D"' in headers["Authorization"]


def test_expiry_is_next_new_york_midnight_dst_correct():
    cases = [
        (datetime(2026, 10, 12, 14, 0, tzinfo=timezone.utc), "2026-10-13T00:00:00-04:00"),
        # fall back (Nov 1 2026, 25-hour day): 10:00 EST -> midnight is EST
        (datetime(2026, 11, 1, 15, 0, tzinfo=timezone.utc), "2026-11-02T00:00:00-05:00"),
        # 23:00 EDT on Oct 31: next midnight is still EDT, one hour away
        (datetime(2026, 11, 1, 3, 0, tzinfo=timezone.utc), "2026-11-01T00:00:00-04:00"),
        # spring forward (Mar 8 2026, 23-hour day)
        (datetime(2026, 3, 8, 15, 0, tzinfo=timezone.utc), "2026-03-09T00:00:00-04:00"),
    ]
    for moment, expected in cases:
        assert tokens.next_ny_midnight(moment).isoformat() == expected


def test_token_is_dead_from_2355_new_york(fake_clock):
    token = tokens.new_token("a-token", "a-secret")
    fake_clock.t = 13 * 3600 + 54 * 60 + 59  # 23:54:59 New York
    token.last_renew_at = clock.now()
    assert tokens.state_of(token) == tokens.ACTIVE
    fake_clock.t += 1  # 23:55:00
    token.last_renew_at = clock.now()
    assert tokens.state_of(token) == tokens.DEAD
    assert tokens.state_of(None) == tokens.NO_TOKEN


def test_idle_risk_after_110_minutes(fake_clock):
    token = tokens.new_token("a-token", "a-secret")
    fake_clock.t = 110 * 60
    assert tokens.state_of(token) == tokens.ACTIVE
    fake_clock.t = 110 * 60 + 1
    assert tokens.state_of(token) == tokens.IDLE_RISK


def test_keyring_failure_falls_back_to_no_token(run, monkeypatch):
    """No window station (cron) + nothing in the DPAPI fallback either:
    a bare token read degrades to NO_TOKEN, it does not crash the command."""

    def broken(service, name):
        raise KeyringError("backend failed with secret-ish text")

    monkeypatch.setattr(keyring, "get_password", broken)
    code, out, err = run("status")
    assert code == 0
    assert out["data"] == {"tokenPresent": False, "state": "NO_TOKEN"}
    assert err is None


def test_keyring_failure_consumer_key_still_errors_when_fallback_empty(run, monkeypatch):
    """Consumer key/secret are required, not optional: still a config error
    when BOTH keyring and the DPAPI fallback have nothing for them."""

    def broken(service, name):
        raise KeyringError("backend failed")

    monkeypatch.setattr(keyring, "get_password", broken)
    code, out, err = run("login", "--timeout", "5")
    assert code == 9 and out is None and err["error"] == "config"


def test_keyring_failure_uses_dpapi_fallback_when_present(run, monkeypatch, dpapi_fallback):
    """The real fix: keyring unreachable, but the DPAPI mirror has the token
    from an earlier successful (interactive) write -- status succeeds."""
    token = tokens.new_token(FAKE_TOKEN, FAKE_TOKEN_SECRET)
    dpapi_fallback["ETRADE_ACCESS_TOKEN"] = token.to_json()

    def broken(service, name):
        raise KeyringError("no window station")

    monkeypatch.setattr(keyring, "get_password", broken)
    code, out, err = run("status")
    assert code == 0 and err is None
    assert out["data"]["tokenPresent"] is True


def test_status_without_and_with_token(run, store, fake_clock):
    code, out, _ = run("status")
    assert code == 0 and out["data"] == {"tokenPresent": False, "state": "NO_TOKEN"}
    put_token(store)
    code, out, _ = run("status")
    data = out["data"]
    assert code == 0 and data["state"] == "ACTIVE" and data["tokenPresent"] is True
    assert data["expiresAt"] == "2026-10-13T00:00:00-04:00"
    assert data["secondsToHardExpiry"] == 14 * 3600
    assert data["secondsToDeadGuard"] == 14 * 3600 - 300
    assert "oauth_token" not in str(out)
    fake_clock.t = 13 * 3600 + 55 * 60
    assert run("status")[1]["data"]["state"] == "DEAD"


def test_request_token_and_verifier_exchange(etrade, store):
    etrade.add(r"/oauth/request_token$", text("request_token.txt"))
    etrade.add(r"/oauth/access_token$", text("access_token.txt"))
    token, secret, url = oauth.get_request_token()
    assert (token, secret) == ("REQTOK_FAKE_0001", "REQSEC_FAKE_0001")
    assert url == (
        "https://us.etrade.com/e/t/etws/authorize"
        f"?key={FAKE_CONSUMER_KEY}&token=REQTOK_FAKE_0001"
    )
    first = etrade.calls[0]
    assert first["method"] == "GET" and first["headers"]["Accept"] == "application/json"
    assert 'oauth_callback="oob"' in first["headers"]["Authorization"]

    stored = oauth.exchange_verifier(token, secret, " ab12c\n")
    assert 'oauth_verifier="ab12c"' in etrade.calls[1]["headers"]["Authorization"]
    assert stored.expires_at.isoformat() == "2026-10-13T00:00:00-04:00"
    assert tokens.load().oauth_token == "ACCTOK_FAKE_0002"
    assert "ACCTOK_FAKE_0002" not in repr(stored)  # secrets stay out of repr


def test_renew_updates_only_last_renew_at(etrade, store, fake_clock):
    before = put_token(store, renewed=START - timedelta(minutes=100))
    etrade.add(r"/oauth/renew_access_token$", text("renewed.txt"))
    fake_clock.t = 60
    after = oauth.renew()
    assert after.oauth_token == before.oauth_token
    assert after.last_renew_at == clock.now()
    assert tokens.load().last_renew_at == clock.now()
    assert tokens.load().expires_at == before.expires_at


def test_failed_renew_keeps_stored_token(etrade, store):
    put_token(store)
    saved = stored_token_json(store)
    etrade.add(r"/oauth/renew_access_token$", R(401, "", "text/html"))
    with pytest.raises(LoginNeeded):
        oauth.renew()
    assert stored_token_json(store) == saved
    etrade.routes.clear()
    etrade.add(r"/oauth/renew_access_token$", err_json(500, "err_670.json"))
    with pytest.raises(Unavailable):
        oauth.renew()
    assert stored_token_json(store) == saved
