"""HTTP client: allowlist, retry classes, pacing across processes, deadline, config."""

import json
import threading

import pytest
import requests

from woden_data import __version__, config, http
from woden_data.cache import Cache
from woden_data.deadline import Deadline, Watchdog
from woden_data.errors import (
    ConfigError,
    DeadlineExceeded,
    HostNotAllowed,
    NetworkError,
    NotFound,
    RateLimited,
    SourceError,
    Unavailable,
)

from .conftest import R

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/GME"
HOSTS = [
    "query1.finance.yahoo.com", "query2.finance.yahoo.com", "feeds.finance.yahoo.com",
    "api.nasdaq.com", "www.nasdaq.com", "www.sec.gov", "data.sec.gov", "apewisdom.io",
    "api.stocktwits.com", "www.reddit.com", "cdn.cboe.com", "cdn-api.cboe.com", "www.cboe.com", "home.treasury.gov",
    "www.nasdaqtrader.com", "openinsider.com", "finviz.com", "fc.yahoo.com",
    "www.bls.gov", "www.federalreserve.gov", "www.bea.gov", "nfs.faireconomy.media", "efts.sec.gov",  # T8 calendar hosts
    "news.google.com", "www.prnewswire.com",  # lane news: company-news, market-headlines
    "www.earningswhispers.com",  # lane earnloop: earnings-week
    "cdn.finra.org",  # lane scF: short volume and short interest files
]


@pytest.fixture
def client(web):
    cache = Cache()
    c = http.Client(Deadline(60), cache)
    yield c
    c.close()
    cache.close()


def test_allowlist_rejects_other_host_non_get_and_plain_http(web, client):
    bad = [
        ("GET", "https://example.com/x"),
        ("GET", "https://query1.finance.yahoo.com.evil.test/x"),
        ("GET", "http://query1.finance.yahoo.com/x"),
        ("GET", "https://user@query1.finance.yahoo.com/x"),
        ("POST", CHART),
        ("PUT", CHART),
        ("DELETE", CHART),
    ]
    for method, url in bad:
        with pytest.raises(HostNotAllowed):
            client.request(method, url)
    assert web.calls == []  # nothing left the process
    for host in HOSTS:
        http.check_allowed("GET", f"https://{host}/x")


def test_host_table_has_every_host_and_the_paces():
    assert sorted(http.HOSTS) == sorted(HOSTS)
    gaps = {h: p.min_gap for h, p in http.HOSTS.items()}
    assert gaps["query1.finance.yahoo.com"] == 0.5
    assert gaps["api.nasdaq.com"] == 1.0
    assert gaps["www.sec.gov"] == 0.2 and gaps["data.sec.gov"] == 0.2  # 5 requests a second at most
    assert gaps["www.reddit.com"] == 65
    assert gaps["cdn.cboe.com"] == 0.5


def test_redirects_follow_listed_hosts_only(web, client):
    web.add("chart/GME", R(302, "", headers={"Location": "https://evil.example/x"}))
    with pytest.raises(HostNotAllowed):
        client.get(CHART)
    assert web.count() == 1
    web.routes.clear()  # a redirect to another listed host is followed
    web.add("query1.*chart/GME", R(301, "", headers={"Location": "https://query2.finance.yahoo.com/y"}))
    web.add("query2.finance.yahoo.com/y", R(200, '{"a": 1}'))
    assert client.get(CHART) == {"a": 1}


def test_429_retries_twice_with_backoff_then_rate_limited(web, client, fake_clock):
    web.add("chart/GME", R(429, "Too Many Requests", "text/plain"))
    with pytest.raises(RateLimited) as caught:
        client.get(CHART)
    assert caught.value.exit_code == 4
    assert web.count() == 3  # first try + 2 retries
    assert [round(s, 2) for s in fake_clock.sleeps if s >= 1] == [1.0, 2.0]  # exponential
    web.routes.clear()
    web.add("chart/GME", R(429, "", headers={"Retry-After": "7"}), R(200, "{}"))
    assert client.get(CHART) == {}
    assert 7.0 in fake_clock.sleeps  # the Retry-After header sets the wait


def test_5xx_retries_twice_then_unavailable(web, client):
    web.add("chart/GME", R(503, "down", "text/html"))
    with pytest.raises(Unavailable) as caught:
        client.get(CHART)
    assert caught.value.exit_code == 5
    assert web.count() == 3
    web.calls.clear()
    web.routes.clear()
    web.add("chart/GME", R(500, "x"), R(200, '{"ok": 1}'))
    assert client.get(CHART) == {"ok": 1}


def test_network_error_retries_once_then_exit_7(web, client):
    web.add("chart/GME", requests.ConnectionError("boom"))
    with pytest.raises(NetworkError) as caught:
        client.get(CHART)
    assert caught.value.exit_code == 7
    assert web.count() == 2
    assert "boom" not in caught.value.reason  # no raw exception text


def test_html_for_json_404_and_rate_body(web, client):
    web.add("chart/GME", R(200, "<html>Sorry</html>", "text/html"))
    with pytest.raises(SourceError) as caught:
        client.get(CHART)
    assert caught.value.exit_code == 6
    web.routes.clear()
    web.add("chart/GME", R(404, "{}"))
    with pytest.raises(NotFound):
        client.get(CHART)
    web.routes.clear()
    web.calls.clear()
    web.add("chart/GME", R(200, "Too Many Requests", "text/plain"))
    with pytest.raises(RateLimited):
        client.get(CHART)
    assert web.count() == 3  # a rate-limit body is retried like HTTP 429


def test_user_agent_browser_and_sec(web, client, monkeypatch):
    web.add(".*", R(200, "{}"))
    client.get(CHART)
    assert "Mozilla/5.0" in web.calls[0]["headers"]["User-Agent"]
    assert web.calls[0]["timeout"] == (10.0, 20.0)
    with pytest.raises(ConfigError) as caught:  # no contact set: the SEC user agent cannot be built
        client.get("https://data.sec.gov/x")
    assert caught.value.exit_code == 9 and "WODEN_DATA_SEC_CONTACT" in caught.value.reason
    monkeypatch.setenv("WODEN_DATA_SEC_CONTACT", "FAKE_CONTACT_1")
    client.get("https://data.sec.gov/x")
    assert web.calls[-1]["headers"]["User-Agent"] == f"woden-tools/{__version__} (FAKE_CONTACT_1)"


def test_pacing_holds_across_two_clients_on_one_sqlite_file(web, fake_clock):
    web.add(".*", R(200, "{}"))
    a, b = Cache(), Cache()  # two connections, one file (as two processes would have)
    with http.Client(Deadline(60), a) as one, http.Client(Deadline(60), b) as two:
        one.get(CHART)
        two.get(CHART)
        one.get(CHART)
    assert [c["at"] for c in web.calls] == pytest.approx([0.0, 0.5, 1.0])
    a.close()
    b.close()


def test_pacing_wait_longer_than_the_time_left_fails_at_once(web, fake_clock):
    web.add(".*", R(200, "{}"))
    cache = Cache()
    reddit = "https://www.reddit.com/r/stocks/new/.rss"
    with http.Client(Deadline(30), cache) as c:
        c.get(reddit, expect="text")
        before = len(fake_clock.sleeps)
        with pytest.raises(RateLimited):  # the next slot is 65 s away, 30 s are left
            c.get(reddit, expect="text")
        assert len(fake_clock.sleeps) == before  # it did not sleep
        assert web.count() == 1
    cache.close()


def test_may_call_asks_without_waiting_or_taking_a_slot(web, fake_clock):
    web.add(".*", R(200, "{}"))
    cache = Cache()
    with http.Client(Deadline(120), cache) as c:
        assert c.may_call("www.reddit.com")
        c.get("https://www.reddit.com/r/stocks/new/.rss", expect="text")
        assert not c.may_call("www.reddit.com")
        assert c.wait_needed("www.reddit.com") == pytest.approx(65)
        assert not c.may_call("www.reddit.com")  # asking twice changes nothing
        fake_clock.t += 65
        assert c.may_call("www.reddit.com")
        with pytest.raises(HostNotAllowed):
            c.may_call("example.com")
    cache.close()


def test_backoff_that_passes_the_deadline_stops_early(web, fake_clock):
    web.add("chart/GME", R(503, "x"))
    cache = Cache()
    with http.Client(Deadline(0.9), cache) as c:  # the first backoff is 1 s
        with pytest.raises(Unavailable):
            c.get(CHART)
    assert web.count() == 1
    assert fake_clock.sleeps == []
    cache.close()


def test_deadline_sleep_fails_instead_of_passing_the_deadline(fake_clock):
    deadline = Deadline(5)
    with pytest.raises(DeadlineExceeded):
        deadline.sleep(6)
    assert fake_clock.sleeps == []
    fake_clock.t = 6
    with pytest.raises(DeadlineExceeded):
        deadline.check()


def test_watchdog_fires_once_and_leaves_no_thread():
    fired = []
    dog = Watchdog(0.05, exit_fn=fired.append)
    dog.start()
    dog._thread.join(1)
    assert fired == [config.EXIT_NETWORK]
    quiet = Watchdog(30, exit_fn=fired.append)
    quiet.start()
    quiet.stop()
    assert fired == [config.EXIT_NETWORK]
    assert not any(t.name == "watchdog" and t.is_alive() for t in threading.enumerate())


def test_settings_env_first_then_json_file(monkeypatch, tmp_path):
    assert config.setting("SEC_CONTACT") is None
    (tmp_path / "woden-data.json").write_text(json.dumps({"SEC_CONTACT": "FAKE_CONTACT_2"}))
    assert config.sec_contact() == "FAKE_CONTACT_2"
    monkeypatch.setenv("WODEN_DATA_SEC_CONTACT", "FAKE_CONTACT_3")
    assert config.sec_contact() == "FAKE_CONTACT_3"


def test_response_cache_ttl_and_database_schema(fake_clock):
    cache = Cache()
    cache.put_response("k", "yahoo_chart", "body", fake_clock.now())
    fake_clock.t = 59
    assert cache.get_response("k", 60, fake_clock.now())[0] == "body"
    fake_clock.t = 61
    assert cache.get_response("k", 60, fake_clock.now()) is None
    tables = {r[0] for r in cache.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"bars", "bars_meta", "responses", "rate"} <= tables
    cache.close()
