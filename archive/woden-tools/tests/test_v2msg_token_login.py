"""v2msg item 14: log in at once after the daily expiry, retry, alert only after 2 failures."""

import subprocess
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from woden_etrade import token_watch as tw

# 11/24 22:55 CT = 23:55 New York (dead guard). 23:00 CT = midnight New York (the real expiry).
GUARD = datetime(2026, 11, 25, 4, 55, tzinfo=timezone.utc)
MIDNIGHT = GUARD + timedelta(minutes=5)


class Fake(tw.Probes):
    """A dead token. Each login takes the next result; exit 0 makes the token ACTIVE."""

    def __init__(self, *logins):
        self.state, self.results, self.logins = "DEAD", list(logins), 0
        super().__init__(lambda: (self.state, 1), lambda: (True, None, False), self.login, lambda now, log: (True, None))

    def login(self):
        self.logins += 1
        result = self.results.pop(0)
        if result[0] == 0:
            self.state = "ACTIVE"
        return result


def at(minutes):
    return MIDNIGHT + timedelta(minutes=minutes)


def test_no_login_before_midnight_then_login_at_once():
    st, probe = {}, Fake((0, ""))
    guard = tw.run(GUARD, st, probe)
    assert guard["etrade"] == "EXPIRING" and guard["lines"] == [] and probe.logins == 0
    first = tw.run(MIDNIGHT, st, probe)
    assert first["etrade"] == "LOGGED_IN" and first["lines"] == [] and probe.logins == 1


def test_fail_fail_gives_one_alert_then_one_recovery_line():
    st, probe = {}, Fake((5, "x"), (5, "x"), (0, ""))
    lines = [tw.run(at(m), st, probe)["lines"] for m in (0, 5, 185)]
    assert probe.logins == 3  # 23:00, 23:05, then 3 h after the 2nd try
    assert lines[0] == []
    assert lines[1][0].startswith("E*TRADE API LOGIN FAILING (our automatic login, not an E*TRADE outage): login failed 2 time(s)")
    assert lines[2] == ["E*TRADE API login works again (token ACTIVE). It was failing since 23:05 CT."]
    assert tw.run(at(190), st, probe)["lines"] == [] and st["etrade"] == {}


def test_fail_then_ok_gives_no_alert_and_resets_the_count():
    st, probe = {}, Fake((8, "timeout after 240 s"), (0, ""))
    assert tw.run(at(0), st, probe)["lines"] == []
    assert tw.run(at(5), st, probe)["lines"] == [] and probe.logins == 2
    assert st["etrade"] == {}


def test_one_fast_retry_then_every_3_hours():
    st, probe = {}, Fake(*[(8, "browser error (TimeoutError)")] * 5)
    for minutes in range(0, 190, 5):
        tw.run(at(minutes), st, probe)
    assert probe.logins == 3  # 23:00, 23:05, then 02:05 (3 h later)


def test_at_most_3_tries_per_new_york_day_and_one_alert_per_incident():
    """Owner 11/28: "stop spamming me" + no E*TRADE login hammering. A whole failing day: 3 tries, 1 line,
    and the line never says E*TRADE is down. The next New York day gets 3 new tries."""
    st, probe = {}, Fake(*[(8, "browser error (TimeoutError)")] * 10)
    lines = []
    for minutes in range(0, 24 * 60, 5):  # 23:00 CT 11/24 to 22:55 CT 11/25 = one New York day
        lines += tw.run(at(minutes), st, probe)["lines"]
    assert probe.logins == 3
    assert len(lines) == 1 and "not an E*TRADE outage" in lines[0]
    assert "E*TRADE DOWN" not in lines[0] and "STILL" not in lines[0]
    tw.run(at(24 * 60), st, probe)  # 23:00 CT 11/25 = midnight New York: a new day
    assert probe.logins == 4


def test_authorize_refusal_retries_every_3_hours_with_no_fast_tries():
    from woden_etrade import login
    st, probe = {}, Fake(*[(8, login.AUTH_REFUSED_REASON)] * 5)
    for minutes in range(0, 250, 5):
        tw.run(at(minutes), st, probe)
    assert probe.logins == 2  # 23:00, then 02:00
    assert "sms_needed" not in st["etrade"]  # it keeps trying: a refusal is not an SMS or password stop
    assert st["etrade"]["last_login_reason"].lower().startswith(tw.REFUSED_MARK)


def test_a_proven_key_service_fault_keeps_the_3_hour_gap_and_says_what_was_measured():
    from woden_etrade import login
    why = login.auth_refused_reason(502)
    st, probe = {}, Fake(*[(8, why)] * 5)
    lines = [line for minutes in range(0, 250, 5) for line in tw.run(at(minutes), st, probe)["lines"]]
    assert probe.logins == 2  # 23:00, then 02:00: the same gap as any refusal
    assert len(lines) == 1  # one alert per incident
    assert lines[0].startswith("E*TRADE API LOGIN FAILING (our web log on works; E*TRADE's own API key service gives errors): ")
    assert "HTTP 502" in lines[0] and "not an E*TRADE outage" not in lines[0]
    # without that proof the line is the owner's 11/28 wording
    st, probe = {}, Fake(*[(8, login.AUTH_REFUSED_REASON)] * 5)
    lines = [line for minutes in range(0, 250, 5) for line in tw.run(at(minutes), st, probe)["lines"]]
    assert len(lines) == 1 and "(our automatic login, not an E*TRADE outage)" in lines[0]


@pytest.mark.parametrize("why", [
    "2FA needed (SMS code): run `woden-etrade login --headed` one time and type the code in the window",
    "E*TRADE rejected the username or password",
    "login form still shown 15 s after submit (rejected or page changed)",
    "page after login not recognised (page changed?)",
    "",
])
def test_sms_or_password_failure_alerts_at_once_and_never_retries(why):
    st, probe = {}, Fake((8, why))
    first = tw.run(at(0), st, probe)
    assert len(first["lines"]) == 1 and "no retry" in first["lines"][0]
    assert ("needs an SMS code" in first["lines"][0]) == why.startswith("2FA")
    for minutes in (5, 45, 120):
        tw.run(at(minutes), st, probe)
    assert probe.logins == 1


def test_login_command_names_the_mode_and_success_has_no_reason(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, timeout=kwargs["timeout"])
        return SimpleNamespace(returncode=0, stdout='{"ok":true}\n', stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert tw.etrade_login() == (0, "")
    assert seen["command"][3:6] == ["login", "--mode", "auto"]
    assert seen["timeout"] < tw.LOCK_STALE_MIN * 60  # the lock outlives the longest login


def test_dry_run_prints_the_plan_and_changes_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(tw.clock, "now", lambda: MIDNIGHT)
    probe = Fake()
    args = ["--dry-run", "--state", str(tmp_path / "s.json"), "--log", str(tmp_path / "l.log")]
    assert tw.main(args, probe) == 0
    out = capsys.readouterr().out
    assert "this run would: login --mode auto" in out and "next expiry 2026-11-25 23:00 CT" in out
    assert probe.logins == 0 and list(tmp_path.iterdir()) == []
