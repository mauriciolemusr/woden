"""The alert rule (design 6.2, v1 3.3): ingest items, cluster them, confirm relays, send each alert once.

Rules in short:
1. Held or watchlist name with a material tag: alert at once when a primary source (SEC, newsroom, wire, halt feed,
   government feed) has it. A relay-only item (FinancialJuice, Bluesky, Google News) on a HELD name with a tier-1 tag
   alerts as UNCONFIRMED. Other relay-only items wait for a second source or a 2% price move in 5 minutes, 10 minutes at most.
2. Market-wide shock (Fed outside a meeting, tariff or export rule, war or attack, a market remark by the President,
   Treasury or Fed chair): alert when a government source has it or a second source agrees within 10 minutes.
3. Price shock with no news yet: see `futures.py`; `shock()` here applies the same 6-hour limit.
4. One alert per name and event type per 6 hours. "confirmed" and "reversed" updates are allowed.
5. An item older than MAX_AGE when first seen (the first poll reads 100 old filings) is stored and never alerts.
6. An SEC filing never alerts from its form or item codes. The watcher reads the document first (`filing_read`). Only
   a reading of `event` alerts; `routine` is stored; `held` is stored with a reason for review. No reader = no alert.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import dedupe, filing_rules
from .filing_read import Deferred
from .store import Store
from .tags import TIER1, halt_words, tag_item
from .watchsets import WatchSet
from ..sources.news_watch_feeds import PRIMARY
from ..pctfmt import pct_text

CT = ZoneInfo("America/Chicago")
SIX_H = 6 * 3600
CONFIRM_WINDOW = 600  # seconds a relay waits for a second source
MAX_AGE = 1800  # seconds: an item published longer ago than this never alerts
MOVE_CONFIRM_PCT = 2.0
REVERSALS = {("resign", "reinstate"), ("reinstate", "resign")}  # a flip inside one cluster is a "reversed" update
# a "reversed" update needs the company's own word: an SEC filing (8-K item 5.02), its newsroom, or its release on a
# wire. A relay or an outlet line (FinancialJuice, Bluesky) never flips a story (12-03 alerts 36-38).
REVERSAL_FAMILIES = {"filing", "newsroom", "wire"}
STORY_DAYS = 3 * 86400  # a relay-only story already alerted in the last 3 days is not alerted again
SAME_STORY = 0.6  # word match (Jaccard) for "the same story"; "notes proposed" then "notes priced" is new
SIMILAR = 0.5  # market stories: shared words over the shorter title

EVENT_WORDS = {
    "officer_change": "officer or director change", "restatement": "restatement or non-reliance on past results",
    "bankruptcy": "bankruptcy", "delisting": "delisting notice", "halt": "trading halt", "mna": "deal or merger news",
    "probe": "probe or legal action", "guidance": "guidance change", "results": "results", "offering": "share offering",
    "restructuring": "restructuring or impairment", "fed": "Fed action", "tariff": "tariff, export rule or sanction",
    "war": "war or attack", "president_remark": "market remark by a top official", "futures_shock": "futures price shock",
    "crude_shock": "crude oil shock", "yield_shock": "10-year yield shock", "pause": "5-minute volatility pause",
    "insider_buy": "insider buying", "insider_sell": "insider selling",
}
# one plain line: why the event matters to him (message standard v1). An event kind that a filing can build
# (officer change, restatement, bankruptcy, delisting, deal, results, offering, restructuring) has NO such line:
# the alert states the fact only.
WHY_WORDS = {
    "halt": "It cannot trade until it reopens; expect a gap at the reopen.",
    "pause": "A sharp move tripped the exchange limit; check your stop.",
    "probe": "Legal risk can weigh on the stock.",
    "guidance": "The company changed its own forecast; the stock often follows.",
    "fed": "Rate moves hit the whole market.",
    "tariff": "Trade rules can hit exposed stocks fast.",
    "war": "Risk-off moves can hit the whole market.",
    "president_remark": "A top official's words can move the market.",
    "futures_shock": "A sharp futures move with no news yet.",
    "crude_shock": "A big oil move hits energy, airlines and inflation bets.",
    "yield_shock": "A big rate move hits growth stocks first.",
}
SUB_WORDS = {"resign": "stepping down", "reinstate": "reinstated", "appoint": "newly appointed"}
SOURCE_LABELS = {
    "sec_8k": "SEC 8-K", "sec_6k": "SEC 6-K", "sec_4": "SEC Form 4", "fj": "FinancialJuice", "halts_nasdaq": "Nasdaq halt feed",
    "halts_nyse": "NYSE halt feed", "fed": "Federal Reserve", "prn": "PR Newswire", "gnews_wire": "Google News (wire sites)",
}


def source_label(source: str, watch: WatchSet | None = None) -> str:
    if source in SOURCE_LABELS:
        return SOURCE_LABELS[source]
    if source.startswith("wh"):
        return "White House"
    if source.startswith("bsky:"):
        return f"Bluesky ({source[5:]})"
    if source.startswith("newsroom:"):
        sym = source[9:]
        return f"{watch.name_of(sym) if watch else sym} newsroom"
    return source


def ct_hm(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(CT).strftime("%H:%M:%S") + " CT" if ts else "MISSING"


STOP_CODE = re.compile(r"trading halt (.*?)\s*\(")
EXCHANGE = {"halts_nasdaq": "Nasdaq", "halts_nyse": "NYSE"}


_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)(\s?(?:trillion|billion|million|thousand|bn|mm|[BMK])\b)?")
_LINK = re.compile(r"https?://\S+|\b[\w-]+\.[a-z]{2,3}/\S+")


def plain_headline(text: str) -> str:
    """A headline as plain text: no bold marks, no links, no `$` amounts. A line with `$` and no `%` fails format_check
    (a price needs its percent), and the price line is the only place for a price."""
    t = re.sub(r"\*+", "", text or "")
    t = _LINK.sub("", t)
    t = _MONEY.sub(lambda m: f"{m.group(1)}{m.group(2) or ''} dollars", t)
    return re.sub(r"\s+", " ", t).strip()


def _clip(text: str, n: int = 400) -> str:
    """The full headline. Never cut mid-word (12-03: 'senators se….'). A very long text is cut at a sentence end."""
    t = plain_headline(text).rstrip(".")
    if len(t) <= n:
        return t
    cut = max(t.rfind(". ", 0, n), t.rfind("; ", 0, n), t.rfind(" — ", 0, n))
    return t[:cut].rstrip(" .;—") if cut > 40 else t


def ct_short(ts: float | None) -> str:
    """HH:MM CT (message standard v1 title time)."""
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(CT).strftime("%H:%M") + " CT" if ts else "time unknown"


def title_line(label: str, what: str, ts: float | None) -> str:
    return f"**🚨 {label} · {what} · {ct_short(ts)}**"


def price_line(price: dict | None, held: str | None) -> str:
    """"$153.56 · **-7.0%** today (09:07 CT) · you hold 20 shares". No raw labels, no internal codes."""
    pos = f" · you hold {held}" if held else " · on your watchlist"
    if not price or price.get("price") is None or price.get("pct") is None:
        return "No live price yet" + pos + "."  # a price with no percent fails format_check, and 0.0% would be a guess
    pct_s = f"**{pct_text(price['pct'])}** today"  # never "-0.0%"
    when = ""
    try:
        when = " (" + ct_short(datetime.fromisoformat(price["asOf"]).timestamp()) + ")" if price.get("asOf") else ""
    except (TypeError, ValueError):
        when = ""
    return f"${price['price']:,.2f} · {pct_s}{when}{pos}"


class Engine:
    def __init__(self, store: Store, watch: WatchSet, price_fn=None, move_fn=None, replay: bool = False, max_age: float = MAX_AGE):
        self.store, self.watch = store, watch
        self.price_fn = price_fn  # symbol -> {price, pct, asOf, source} or None
        self.move_fn = move_fn  # symbol -> percent move over 5 minutes or None
        self.replay = replay
        self.max_age = max_age
        self.reader = None  # FilingReader; the poll run and the replay set it
        self.defer_reads = False  # True: ingest only queues a filing; the caller runs read_pending
        self.stats = {"items": 0, "duplicates": 0, "stale": 0, "alerts": 0, "updates": 0}

    # ---- ingest -----------------------------------------------------------------------------------------------
    def ingest(self, item: dict, now: float) -> list[dict]:
        if self.store.has_key(item["key"]):
            self.stats["duplicates"] += 1
            return []
        self.stats["items"] += 1
        filing = item.get("family") == "filing"
        tags, sub, market = ([], None, []) if filing else tag_item(item)  # a filing's codes decide nothing
        tickers = self.watch.tickers_in(item)
        pub = item["published"].timestamp() if item.get("published") else None
        if pub is None:
            item["published"] = datetime.fromtimestamp(now, timezone.utc)
            pub = now
        stale = (now - pub) > self.max_age
        if item.get("halt") and item["halt"].get("resumed"):
            stale = True  # a halt that already ended is not news now
        if filing:
            return self._queue_filing(item, now, tickers, stale)
        subjects: list[tuple[str, str]] = []
        if tags:
            subjects += [(t, tags[0]) for t in tickers]
        if market:
            subjects.append(("MARKET", market[0]))
        cids = [self._attach(item, name, event, sub, now, pub) for name, event in subjects]
        self.store.add_item(item, now, tickers, tags, market, sub, cids[0] if cids else None)
        alerts: list[dict] = []
        for cid in cids:
            if stale:
                self.stats["stale"] += 1
                continue
            alerts += self._evaluate(cid, item, sub, now)
        return alerts

    # ---- filings: read first, then decide ------------------------------------------------------------------
    def _queue_filing(self, item: dict, now: float, tickers: list[str], stale: bool) -> list[dict]:
        self.store.add_item(item, now, tickers, [], [], None, None)
        if not tickers:
            return []
        if stale:
            self.stats["stale"] += 1
            return []
        self.store.add_filing(item, tickers[0])
        return [] if self.defer_reads else self.read_pending(now)

    def read_pending(self, now: float) -> list[dict]:
        """Read the queued filings, oldest first. A run limit stops the loop: the rest waits for the next run."""
        alerts: list[dict] = []
        if self.reader is None:
            return alerts
        for row in self.store.pending_filings():
            key, name = row["key"], row["symbol"]
            if now - row["published_at"] > self.max_age:
                self.store.set_filing(key, outcome=filing_rules.HELD, read_at=now,
                                      reason=f"not read within {self.max_age / 60:.0f} minutes of filing")
                continue
            try:
                got = self.reader.read(dict(row), self.watch.name_of(name))
            except Deferred:
                break
            self.store.set_filing(key, outcome=got.outcome, reason=got.reason, event=got.event, sub=got.sub,
                                  fact=got.fact, read_at=now)
            if got.outcome != filing_rules.EVENT:
                continue
            item = {"key": key, "source": row["source"], "family": "filing", "title": row["title"], "form": row["form"],
                    "url": row["url"], "published": datetime.fromtimestamp(row["published_at"], timezone.utc)}
            cid = self._attach(item, name, got.event, got.sub, now, row["published_at"])
            self.store.tag_filing_item(key, got.event, got.sub, cid)
            alerts += self._evaluate(cid, item, got.sub, now)
        return alerts

    def _filing_line(self, key: str) -> tuple[str, str, str] | None:
        """(fact, url, fact line with the filing link) of a filing that was read as an event."""
        row = self.store.filing(key)
        if row is None or not row["fact"]:
            return None
        fact = row["fact"]
        end = "" if fact.endswith("…") else "."
        return fact, row["url"], f"{fact}{end} [Read the filing]({row['url']})"

    def _attach(self, item, name, event, sub, now, pub) -> int:
        key = dedupe.cluster_key(name, event)
        cid = None
        for row in self.store.clusters_in_window(key, now - SIX_H):
            if row["first_public"] is not None and abs(pub - row["first_public"]) > SIX_H:
                continue  # an old story that was first seen in the same run is another event
            if name != "MARKET" or dedupe.overlap(item["title"], row["title"] or "") >= SIMILAR:
                cid = row["id"]
                break
        if cid is None:
            cid = self.store.new_cluster(key, name, event, sub, now, pub, item["title"])
        else:
            self.store.touch_cluster(cid, now, pub)
        self.store.add_cluster_source(cid, item["source"], item["family"], now, pub)
        return cid

    # ---- decide -----------------------------------------------------------------------------------------------
    def _evaluate(self, cid: int, item: dict, sub: str | None, now: float) -> list[dict]:
        c = self.store.cluster(cid)
        srcs = self.store.cluster_sources(cid)
        if c["alerted_at"] is not None:
            return self._followup(c, item, sub, now)
        if now - (c["first_public"] or c["first_seen"]) > self.max_age:  # the story is old: a late follow-up is not breaking news
            self.store.set_cluster(cid, state="old")
            return []
        name, event = c["name"], c["event"]
        primary = [s for s in srcs if s["family"] in PRIMARY]
        if name == "MARKET":
            gov = [s for s in srcs if s["family"] in ("gov", "wire")]
            first = min(s["first_seen"] for s in srcs)
            second_ok = len(srcs) >= 2 and sorted(s["first_seen"] for s in srcs)[1] - first <= CONFIRM_WINDOW
            if gov or second_ok:
                return self._fire(c, now, confirmed=True, why="a government or wire source" if gov else "a second source")
            self.store.set_cluster(cid, state="pending")
            return []
        if not self.watch.is_watched(name):
            return []
        if event == "halt" and not any(s["family"] == "halt" for s in srcs):
            self.store.set_cluster(cid, state="ignored")  # a trading stop comes only from an exchange list
            return []
        held = name in self.watch.held
        if event == "pause" and not held:  # a 5-minute LULD pause is not material for a name he does not hold
            self.store.set_cluster(cid, state="ignored")
            return []
        if primary:
            return self._fire(c, now, confirmed=True, why="a primary source")
        if self._seen_story(c, now):
            self.store.set_cluster(cid, state="suppressed")  # the same story was alerted before; nothing new
            return []
        if len(srcs) >= 2:
            return self._fire(c, now, confirmed=True, why="a second source")
        if event in TIER1 and held:
            return self._fire(c, now, confirmed=False, why="relay only; held name, top-tier tag")
        self.store.set_cluster(cid, state="pending")
        return []

    def _followup(self, c, item, sub, now) -> list[dict]:
        out = []
        flip = c["event"] == "officer_change" and (c["alert_sub"], sub) in REVERSALS
        if flip:  # the company says the opposite of the alert: a reversal (never a "confirmed")
            if item["family"] in REVERSAL_FAMILIES and not self._reversed_before(c["id"]):
                self.store.set_cluster(c["id"], alert_sub=sub, confirmed=1)  # one story = one reversal at most
                out.append(self._update(c, "reversed", item, now, sub))
        elif not c["confirmed"] and item["family"] in PRIMARY and c["state"] == "alerted":
            self.store.set_cluster(c["id"], confirmed=1)
            out.append(self._update(c, "confirmed", item, now))
        return out

    def _reversed_before(self, cid: int) -> bool:
        return self.store.db.execute("SELECT 1 FROM alerts WHERE cluster_id=? AND kind='reversed'", (cid,)).fetchone() is not None

    def _seen_story(self, c, now: float) -> bool:
        """True when a relay-only story was already alerted for this name and event in the last 3 days (same words)."""
        rows = self.store.db.execute(
            "SELECT c.title FROM alerts a JOIN clusters c ON c.id=a.cluster_id WHERE a.name=? AND a.event=? "
            "AND a.kind='alert' AND a.sent_at>=? AND a.cluster_id<>?",
            (c["name"], c["event"], now - STORY_DAYS, c["id"])).fetchall()
        return any(dedupe.token_set_ratio(c["title"] or "", r["title"] or "") >= SAME_STORY for r in rows)

    def _carriers(self, c, head: str, now: float) -> list[str]:
        """Every source we hold that carries this story: the cluster sources + other items on the name with the same words."""
        names = [s["source"] for s in self.store.cluster_sources(c["id"])]
        rows = self.store.db.execute("SELECT source, title FROM items WHERE first_seen_at>=? AND tickers LIKE ?",
                                     (now - SIX_H, f'%"{c["name"]}"%')).fetchall()
        for r in rows:
            if r["source"] not in names and dedupe.overlap(head, r["title"] or "") >= SIMILAR:
                names.append(r["source"])
        return names

    def sweep(self, now: float) -> list[dict]:
        """Pending clusters: after 10 minutes, a 2% move in 5 minutes confirms; else the item expires."""
        out = []
        for c in self.store.pending_clusters():
            if now - c["first_seen"] < CONFIRM_WINDOW:
                continue
            move = None
            if c["name"] != "MARKET" and self.move_fn is not None:
                move = self.move_fn(c["name"])
            if move is not None and abs(move) >= MOVE_CONFIRM_PCT:
                out += self._fire(c, now, confirmed=False, why=f"relay only; price moved {move:+.1f}% in 5 minutes")
            else:
                self.store.set_cluster(c["id"], state="expired")
        return out

    # ---- fire -------------------------------------------------------------------------------------------------
    def _fire(self, c, now: float, confirmed: bool, why: str) -> list[dict]:
        prior = self.store.last_alert(c["name"], c["event"], now - SIX_H)
        if prior is not None:
            self.store.set_cluster(c["id"], state="suppressed")
            return []
        price = None
        if c["name"] != "MARKET" and self.price_fn is not None:
            price = self.price_fn(c["name"])
        alert = self._build(c, now, confirmed, why, price, "alert")
        self.store.set_cluster(c["id"], state="alerted", alerted_at=now, alert_kind="alert", confirmed=int(confirmed),
                               alert_sub=c["sub"])
        self.store.add_alert(c["id"], c["name"], c["event"], "alert", now, c["first_public"], confirmed, alert["text"], self.replay)
        self.stats["alerts"] += 1
        return [alert]

    def _update(self, c, kind: str, item: dict, now: float, sub: str | None = None) -> dict:
        label = self.watch.label(c["name"]) if c["name"] != "MARKET" else "Market"
        who = re.sub(r"^SEC ([68]-K|Form 4)$", "an SEC filing", source_label(item["source"], self.watch))  # no form codes in a message
        ts = item["published"].timestamp() if item.get("published") else now
        ev = EVENT_WORDS.get(c["event"], c["event"])
        if kind == "confirmed":
            line = self._filing_line(item["key"])
            said = f"The earlier alert is now confirmed by {who}" + (f": {line[2]}" if line else ".")
            text = title_line(label, f"{ev} confirmed", ts) + "\n" + said
        else:
            now_w, was_w = SUB_WORDS.get(sub, sub), SUB_WORDS.get(c["alert_sub"], c["alert_sub"])
            text = title_line(label, f"{ev} reversed", ts) + f"\nThe story flipped: now {now_w} ({who}). The earlier alert said {was_w}."
        self.store.add_alert(c["id"], c["name"], c["event"], kind, now, c["first_public"], True, text, self.replay)
        self.stats["updates"] += 1
        return {"kind": kind, "name": c["name"], "event": c["event"], "symbol": None if c["name"] == "MARKET" else c["name"],
                "confirmed": True, "text": text, "cluster_id": c["id"], "alert_at": now, "first_public": c["first_public"],
                "dedupe_key": f"news:{c['name']}:{c['event']}:{kind}:{sub or ''}", "data": {"source": item["source"]}}

    def _build(self, c, now, confirmed, why, price, kind) -> dict:
        """Message standard v1: bold title (emoji, Company (TICKER), event, CT time); one plain line of what happened and
        why it matters; then the price line. No raw labels (Source:, Price:, Position:), no internal codes."""
        w = self.watch
        srcs = self.store.cluster_sources(c["id"])
        items = self.store.cluster_items(c["id"])
        label = w.label(c["name"]) if c["name"] != "MARKET" else "Market"
        event_w = EVENT_WORDS.get(c["event"], c["event"])
        head = next((i["title"] for i in items if i["family"] in PRIMARY and i["form"] is None), None) or (items[0]["title"] if items else c["title"])
        filed = next((f for f in (self._filing_line(i["key"]) for i in items if i["form"]) if f), None)
        stop = next((i for i in items if i["family"] == "halt"), None)
        first_pub = c["first_public"] or c["first_seen"]
        names = [source_label(s["source"], w) for s in srcs]
        if stop is not None:
            m = STOP_CODE.search(stop["title"] or "")
            exch = EXCHANGE.get(stop["source"], "The exchange")
            if c["event"] == "pause":
                what = f"{exch} paused trading for 5 minutes after a sharp price move"
            else:
                what = f"{exch} stopped trading ({halt_words(m.group(1) if m else None)})"
        else:
            what = f"{_clip(head)} ({names[0]})"
        if not confirmed:
            carriers = [source_label(s, w) for s in self._carriers(c, head, now)]
            if len(carriers) >= 2:  # count every source we hold before saying "not confirmed"
                more = f" and {len(carriers) - 3} more" if len(carriers) > 3 else ""
                what = f"{_clip(head)} ({', '.join(carriers[:3])}{more}; no company filing yet)"
            else:
                what = f"Not confirmed yet, only {carriers[0] if carriers else names[0]} has it: {_clip(head)}"
        body = f"{what}. {WHY_WORDS.get(c['event'], '')}".strip()
        if stop is None and filed is not None and confirmed:
            head, body = filed[0], filed[2]  # the fact from the filing text and the link; nothing speculative
        lines = [title_line(label, event_w, first_pub), body]
        if c["name"] != "MARKET":
            lines.append(price_line(price, w.held.get(c["name"])))
        symbol = None if c["name"] == "MARKET" else c["name"]
        return {
            "kind": kind, "name": c["name"], "symbol": symbol, "event": c["event"], "sub": c["sub"], "confirmed": confirmed,
            "why": why, "text": "\n".join(lines), "cluster_id": c["id"], "alert_at": now, "first_public": first_pub,
            "delay_s": round(now - first_pub, 1), "sources": [s["source"] for s in srcs], "price": price,
            "dedupe_key": f"news:{c['name']}:{c['event']}",
            "data": {"title": head, "first_public": ct_hm(first_pub), "sources": [s["source"] for s in srcs], "price": price,
                     **({"filing": filed[1]} if filed else {})},
        }

    # ---- price shocks with no news (futures, crude, yield) ----------------------------------------------------------
    def shock(self, s: dict, now: float) -> list[dict]:
        event = s["event"]
        key = f"{event}:{s['symbol']}:{s['direction']}"
        if self.store.open_cluster(key, now - SIX_H) is not None:
            return []
        cid = self.store.new_cluster(key, "MARKET", event, s["direction"], now, now, s["text"])
        c = self.store.cluster(cid)
        if self.store.last_alert("MARKET", event, now - SIX_H) is not None:
            self.store.set_cluster(cid, state="suppressed")
            return []
        text = (title_line("Market", EVENT_WORDS.get(event, event), now)
                + f"\n{s['text']}, no news found yet. {WHY_WORDS.get(event, '')}".rstrip())
        self.store.set_cluster(cid, state="alerted", alerted_at=now, alert_kind="alert", confirmed=1, alert_sub=s["direction"])
        self.store.add_alert(cid, "MARKET", event, "alert", now, now, True, text, self.replay)
        self.stats["alerts"] += 1
        return [{"kind": "alert", "name": "MARKET", "symbol": None, "event": event, "sub": s["direction"], "confirmed": True,
                 "why": "price shock", "text": text, "cluster_id": c["id"], "alert_at": now, "first_public": now, "delay_s": 0.0,
                 "sources": ["yahoo"], "price": None, "dedupe_key": f"news:MARKET:{event}:{s['symbol']}:{s['direction']}",
                 "data": {k: s[k] for k in ("symbol", "direction", "pct", "price", "asOf", "source", "window")}}]
