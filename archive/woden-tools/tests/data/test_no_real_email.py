"""R-P1 / R-P2: no outbound header and no repo file carries a real email. Only @woden.local is allowed."""

import json
import re
from pathlib import Path

import pytest

from woden_data import config, http
from woden_data.errors import ConfigError

REPO = Path(__file__).resolve().parents[2]
WODEN_SCRIPTS = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/scripts")
REAL_DOMAINS = re.compile(r"@(gmail|outlook|yahoo|icloud|hotmail|proton)", re.I)
ANY_EMAIL = re.compile(r"[^\s@<>()\[\],;]+@([^\s@<>()\[\],;]+)")


@pytest.mark.parametrize("value", [
    "me@gmail.com", "Woden Tools (me@outlook.com)", "x@company.example", "a@woden.local.evil.com",
    "ok@woden.local me@yahoo.com",
])
def test_a_real_email_is_refused_with_exit_9(monkeypatch, value, run):
    monkeypatch.setenv("WODEN_DATA_SEC_CONTACT", value)
    with pytest.raises(ConfigError) as error:
        config.sec_contact()
    assert "use the @woden.local placeholder, never a personal email" in error.value.reason
    assert value not in error.value.reason  # the real value is never printed
    code, out, err = run("fundamentals", "ACME")
    assert code == 9 and out is None and err["error"] == "config"


@pytest.mark.parametrize("value", ["woden-tools@woden.local", "Woden (ops@WODEN.LOCAL)", "woden-tools (no email at all)"])
def test_the_placeholder_or_no_email_passes(monkeypatch, value):
    monkeypatch.setenv("WODEN_DATA_SEC_CONTACT", value)
    assert config.sec_contact() == value


def test_no_host_policy_sends_a_real_email(monkeypatch):
    monkeypatch.setenv("WODEN_DATA_SEC_CONTACT", "woden-tools@woden.local")
    for host, policy in http.HOSTS.items():
        agent = http.user_agent(policy)
        domains = {m.group(1).lower() for m in ANY_EMAIL.finditer(agent)}
        assert domains <= {"woden.local"}, host
        assert not REAL_DOMAINS.search(agent), host


def _files(root: Path):
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".json", ".md", ".txt", ".yaml", ".yml", ".toml"}:
            yield path


def test_no_real_email_domain_in_src_var_or_woden_scripts():
    roots = [REPO / "src", REPO / "var"]
    roots += [WODEN_SCRIPTS] if WODEN_SCRIPTS.is_dir() else []
    hits = []
    for root in roots:
        if not root.is_dir():
            continue
        files = WODEN_SCRIPTS.glob("*.py") if root == WODEN_SCRIPTS else _files(root)
        for path in files:
            if "browser-profile" in path.parts or "login-debug" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if REAL_DOMAINS.search(text):
                hits.append(str(path))  # the path only, never the matching text
    assert hits == []
