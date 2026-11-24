"""The alert rule (design 6.2, v1 3.3): ingest items, cluster them, confirm relays, send each alert once.

Rules in short:
1. Held or watchlist name with a material tag: alert at once when a primary source (SEC, newsroom, wire, halt feed,
   government feed) has it. A relay-only item (FinancialJuice, Bluesky, Google News) on a HELD name with a tier-1 tag
   alerts as UNCONFIRMED. Other relay-only items wait for a second source or a 2% price move in 5 minutes, 10 minutes at most.
2. Market-wide shock (Fed outside a meeting, tariff or export rule, war or attack, a market remark by the President,
   Treasury or Fed chair): alert when a government source has it or a second source agrees within 10 minutes.
3. Price shock with no news yet: see `futures.py`; `shock()` here applies the same 6-hour limit.
4. A LULD 5-minute pause is stored and logged always, and alerts only when the halted symbol is a held name.
   Other halt codes keep rule 1.
5. One alert per name and event type per 6 hours. "confirmed" and "reversed" updates are allowed.
6. An item older than MAX_AGE when first seen (the first poll reads 100 old filings) is stored and never alerts.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import dedupe, render
from .store import Store
from .tags import TIER1, tag_item
from .watchsets import WatchSet
from ..sources.news_watch_feeds import PRIMARY

CT = ZoneInfo("America/Chicago")
SIX_H = 6 * 3600
CONFIRM_WINDOW = 600  # seconds a relay waits for a second source
MAX_AGE = 1800  # seconds: an item published longer ago than this never alerts
MOVE_CONFIRM_PCT = 2.0
REVERSALS = {("resign", "reinstate"), ("reinstate", "resign")}  # a flip inside one cluster is a "reversed" update
SIMILAR = 0.5  # market stories: shared words over the shorter title

EVENT_WORDS = {
    "officer_change": "officer or director change", "restatement": "restatement or non-reliance on past results",
    "bankruptcy": "bankruptcy", "delisting": "delisting notice", "halt": "trading halt", "mna": "deal or merger news",
    "probe": "probe or legal action", "guidance": "guidance change", "results": "results", "offering": "share offering",
    "restructuring": "restructuring or impairment", "fed": "Fed action", "tariff": "tariff, export rule or sanction",
    "war": "war or attack", "president_remark": "market remark by a top official", "futures_shock": "futures price shock",
    "crude_shock": "crude oil shock", "yield_shock": "10-year yield shock", "luld": "5-minute price pause",
}
SOURCE_LABELS = {
    "sec_8k": "SEC 8-K", "sec_6k": "SEC 6-K", "fj": "FinancialJuice", "halts_nasdaq": "Nasdaq halt feed",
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


class Engine:
    def __init__(self, store: Store, watch: WatchSet, price_fn=None, move_fn=None, replay: bool = False, max_age: float = MAX_AGE):
        self.store, self.watch = store, watch
        self.price_fn = price_fn  # symbol -> {price, pct, asOf, source} or None
        self.move_fn = move_fn  # symbol -> percent move over 5 minutes or None
        self.replay = replay
        self.max_age = max_age
        self.stats = {"items": 0, "duplicates": 0, "stale": 0, "alerts": 0, "updates": 0, "luld_logged": 0}
        self.quiet: list[dict] = []  # LULD pauses stored and logged, with no alert (not a held name)

    # ---- ingest -----------------------------------------------------------------------------------------------
    def ingest(self, item: dict, now: float) -> list[dict]:
        if self.store.has_key(item["key"]):
            self.stats["duplicates"] += 1
            return []
        self.stats["items"] += 1
        tags, sub, market = tag_item(item)
        tickers = self.watch.tickers_in(item)
        pub = item["published"].timestamp() if item.get("published") else None
        if pub is None:
            item["published"] = datetime.fromtimestamp(now, timezone.utc)
            pub = now
        stale = (now - pub) > self.max_age
        if item.get("halt") and item["halt"].get("resumed"):
            stale = True  # a halt that already ended is not news now
        subjects: list[tuple[str, str]] = []
        if tags:
            subjects += [(t, tags[0]) for t in tickers]
        if market:
            subjects.append(("MARKET", market[0]))
        cids = [self._attach(item, name, event, sub, now, pub) for name, event in subjects]
        self.store.add_item(item, now, tickers, tags, market, sub, cids[0] if cids else None)
        alerts: list[dict] = []
        luld = bool(tags) and tags[0] == "luld"
        if luld:  # store and log every LULD pause; only a held name may alert
            held = item.get("symbol") in self.watch.held
            self.quiet.append({"symbol": item.get("symbol"), "code": (item.get("halt") or {}).get("code"), "held": held,
                               "at": render.ct_hm(pub), "source": item["source"], "alert": held and not stale})
            if not held:
                self.stats["luld_logged"] += 1
        for (name, _event), cid in zip(subjects, cids):
            if stale:
                self.stats["stale"] += 1
                continue
            if luld and name not in self.watch.held:
                self.store.set_cluster(cid, state="logged")
                continue
            alerts += self._evaluate(cid, item, sub, now)
        return alerts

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
        held = name in self.watch.held
        if primary:
            return self._fire(c, now, confirmed=True, why="a primary source")
        if event in TIER1 and held:
            return self._fire(c, now, confirmed=False, why="relay only; held name, top-tier tag")
        if len(srcs) >= 2:
            return self._fire(c, now, confirmed=True, why="a second source")
        self.store.set_cluster(cid, state="pending")
        return []

    def _followup(self, c, item, sub, now) -> list[dict]:
        out = []
        if not c["confirmed"] and item["family"] in PRIMARY and c["state"] == "alerted":
            self.store.set_cluster(c["id"], confirmed=1)
            out.append(self._update(c, "confirmed", item, now))
        elif c["event"] == "officer_change" and (c["alert_sub"], sub) in REVERSALS:
            self.store.set_cluster(c["id"], alert_sub=sub)
            out.append(self._update(c, "reversed", item, now, sub))
        return out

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
        w = self.watch
        label = w.label(c["name"]) if c["name"] != "MARKET" else "Market"
        what = render.EVENT_TITLE.get(c["event"], c["event"])
        who = render.source_plain(item["source"], w.name_of)
        ts = item["published"].timestamp() if item.get("published") else now
        if kind == "confirmed":
            plain = f"{who} now confirms the earlier alert. Treat it as real."
        else:
            plain = (f"The story flipped: it now reads {render.SUB_PLAIN.get(sub, sub)} ({who}). "
                     f"The earlier alert said {render.SUB_PLAIN.get(c['alert_sub'], c['alert_sub'])}.")
        text = render.assemble(render.title_line("🚨", label, what, ts, kind), plain)
        self.store.add_alert(c["id"], c["name"], c["event"], kind, now, c["first_public"], True, text, self.replay)
        self.stats["updates"] += 1
        return {"kind": kind, "name": c["name"], "event": c["event"], "symbol": None if c["name"] == "MARKET" else c["name"],
                "confirmed": True, "text": text, "cluster_id": c["id"], "alert_at": now, "first_public": c["first_public"],
                "dedupe_key": f"news:{c['name']}:{c['event']}:{kind}:{sub or ''}", "data": {"source": item["source"]}}

    def _plain_line(self, c, items, confirmed: bool, names: list[str]) -> str:
        """One plain line: what happened, then why it matters (and a held note). No codes, no raw labels."""
        w = self.watch
        event = c["event"]
        sec = next((i for i in items if i["form"]), None)
        halt = next((i for i in items if i["family"] == "halt"), None)
        if halt is not None:
            what = render.halt_sentence(render.halt_code(halt["title"]))
        elif sec is not None:
            about = render.FILING_ABOUT.get(event, render.EVENT_TITLE.get(event, event))
            what = f"{w.name_of(c['name'])} filed an SEC report on {about}."
        else:
            head = next((i["title"] for i in items if i["family"] in PRIMARY), None) or (items[0]["title"] if items else c["title"])
            what = render.clean_headline(head)
        parts = [what]
        if not confirmed:
            parts.append(f"Only {', '.join(names[:3])} report{'s' if len(names[:3]) == 1 else ''} it so far.")
        why = render.WHY.get(event, "")
        held = "" if c["name"] == "MARKET" else render.held_note(w.held, c["name"])
        if why:
            parts.append(why)
        if held:
            parts.append(held)
        return " ".join(parts)

    def _build(self, c, now, confirmed, why, price, kind) -> dict:
        w = self.watch
        srcs = self.store.cluster_sources(c["id"])
        items = self.store.cluster_items(c["id"])
        label = w.label(c["name"]) if c["name"] != "MARKET" else "Market"
        first_pub = c["first_public"] or c["first_seen"]
        names: list[str] = []
        for src in srcs:
            n = render.source_plain(src["source"], w.name_of)
            if n not in names:
                names.append(n)
        head = next((i["title"] for i in items if i["family"] in PRIMARY and i["form"] is None), None) or (items[0]["title"] if items else c["title"])
        what = render.EVENT_TITLE.get(c["event"], c["event"])
        plain = self._plain_line(c, items, confirmed, names)
        tag = () if confirmed else ("unconfirmed",)
        text = render.assemble(render.title_line("🚨", label, what, first_pub, *tag), plain, price if c["name"] != "MARKET" else None)
        symbol = None if c["name"] == "MARKET" else c["name"]
        return {
            "kind": kind, "name": c["name"], "symbol": symbol, "event": c["event"], "sub": c["sub"], "confirmed": confirmed,
            "why": why, "text": text, "summary": render.summary_of(text), "cluster_id": c["id"], "alert_at": now,
            "first_public": first_pub, "delay_s": round(now - first_pub, 1), "sources": [s["source"] for s in srcs], "price": price,
            "dedupe_key": f"news:{c['name']}:{c['event']}",
            "data": {"title": head, "first_public": ct_hm(first_pub), "sources": [s["source"] for s in srcs], "price": price},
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
        plain = f"{s['text'][:1].upper()}{s['text'][1:]}. No news found yet. Quotes are delayed about 10 minutes."
        text = render.assemble(render.title_line("🚨", "Market", render.EVENT_TITLE.get(event, event), now), plain)
        self.store.set_cluster(cid, state="alerted", alerted_at=now, alert_kind="alert", confirmed=1, alert_sub=s["direction"])
        self.store.add_alert(cid, "MARKET", event, "alert", now, now, True, text, self.replay)
        self.stats["alerts"] += 1
        return [{"kind": "alert", "name": "MARKET", "symbol": None, "event": event, "sub": s["direction"], "confirmed": True,
                 "why": "price shock", "text": text, "summary": render.summary_of(text), "cluster_id": c["id"], "alert_at": now, "first_public": now, "delay_s": 0.0,
                 "sources": ["yahoo"], "price": None, "dedupe_key": f"news:MARKET:{event}:{s['symbol']}:{s['direction']}",
                 "data": {k: s[k] for k in ("symbol", "direction", "pct", "price", "asOf", "source", "window")}}]
