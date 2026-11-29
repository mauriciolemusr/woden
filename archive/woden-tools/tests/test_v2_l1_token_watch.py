"""v2-L1: token-watch with fake probes (no network, no browser, no model)."""

import json
from datetime import datetime, timedelta, timezone

from woden_etrade import token_watch as tw

T0 = datetime(2026, 11, 24, 6, 0, tzinfo=timezone.utc)


class Fake(tw.Probes):
    def __init__(self, state=("ACTIVE", 5), renew=(True, None, False), login=(0, ""), claude=(True, None)):
        self.state, self.renew, self.login_result, self.claude_result = state, renew, login, claude
        self.renews = self.logins = 0
        super().__init__(self.status, self.do_renew, self.do_login, lambda now, log: self.claude_result)

    def status(self):
        return self.state

    def do_renew(self):
        self.renews += 1
        return self.renew

    def do_login(self):
        self.logins += 1
        return self.login_result


def test_quiet_when_fresh_and_renews_after_30_minutes():
    probe = Fake()
    out = tw.run(T0, {}, probe)
    assert out["lines"] == [] and out["etrade"] == "OK" and probe.renews == 0
    probe.state = ("ACTIVE", 31)
    assert tw.run(T0, {}, probe)["etrade"] == "RENEWED" and probe.renews == 1
    probe.state = ("IDLE_RISK", 115)
    assert tw.run(T0, {}, probe)["etrade"] == "RENEWED"


def test_dead_token_one_login_one_down_line_then_repeat_and_recovery():
    st = {}
    probe = Fake(state=("DEAD", None), login=(5, "browser failed"))
    first = tw.run(T0, st, probe)
    assert first["lines"] == [] and probe.logins == 1  # one failure: no line yet
    again = tw.run(T0 + timedelta(minutes=5), st, probe)
    assert again["lines"][0].startswith("E*TRADE API LOGIN FAILING (our automatic login") and probe.logins == 2
    later = tw.run(T0 + timedelta(minutes=70), st, probe)
    assert later["lines"] == [] and probe.logins == 2  # one alert per incident; next try 3 h later
    probe.state, probe.login_result = ("ACTIVE", 1), (0, "")
    back = tw.run(T0 + timedelta(minutes=75), st, probe)
    assert back["lines"][0].startswith("E*TRADE API login works again") and st["etrade"] == {}


def test_sms_demand_stops_retries():
    st = {}
    probe = Fake(state=("DEAD", None), login=(8, "2FA"))
    out = tw.run(T0, st, probe)
    assert "SMS" in out["lines"][0] and probe.logins == 1
    tw.run(T0 + timedelta(minutes=45), st, probe)
    assert probe.logins == 1


def test_forced_claude_login_failure_gives_down_line_in_one_pass():
    probe = Fake(claude=(False, "claude auth status says loggedIn is false"))
    out = tw.run(T0, {}, probe)
    assert len(out["lines"]) == 1
    assert out["lines"][0].startswith("CLAUDE LOGIN DOWN: claude auth status says loggedIn is false. Since 00:00 CT.")


def test_errors_log_scan_finds_recent_401_only(tmp_path):
    log = tmp_path / "errors.log"
    now = datetime(2026, 11, 24, 6, 0, tzinfo=timezone.utc)  # 00:00 CT
    old = "2026-11-23 23:40:00,001 WARNING x: error_type=ClaudeCodeLoggedOut summary=HTTP 401\n"
    new = "2026-11-23 23:57:10,001 WARNING x: error_type=ClaudeCodeLoggedOut summary=HTTP 401\n"
    log.write_text(old + "Traceback line HTTP 401\n")
    assert tw.scan_errors_log(now, log) == (True, None)
    log.write_text(old + new)
    ok, why = tw.scan_errors_log(now, log)
    assert ok is False and "23:57:10" in why


def test_main_writes_state_log_and_prints_alert(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(tw.clock, "now", lambda: T0)  # outside the pre-midnight guard
    probe = Fake(state=("DEAD", None), login=(5, "x"))
    args = ["--state", str(tmp_path / "s.json"), "--log", str(tmp_path / "l.log"), "--no-claude"]
    assert tw.main(args, probe) == 0 and capsys.readouterr().out == ""  # first failed login
    assert tw.main(args, probe) == 0
    assert capsys.readouterr().out.startswith("E*TRADE API LOGIN FAILING")
    assert json.loads((tmp_path / "s.json").read_text())["etrade"]["down_since"]
    assert "etrade=DOWN" in (tmp_path / "l.log").read_text()
    assert tw.main(args, probe) == 0 and capsys.readouterr().out == ""  # same incident: silent
