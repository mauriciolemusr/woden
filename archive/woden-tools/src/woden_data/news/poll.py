"""One watcher run: poll the sources that are due, ingest, run the shock checks, sweep pending items.

The run ends by itself. Cron starts it every minute, 24/7 (no daemon). Per-source poll gaps are in `news_watch_feeds.source_table`.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from ..errors import SourceError
from ..sources import news_watch_feeds as feeds
from ..sources.news_http import FetchError, Fetcher
from . import details, futures, watchsets
from .engine import MAX_AGE, Engine
from .filing_read import FilingReader

CT = ZoneInfo("America/Chicago")
CIK_URL = "https://www.sec.gov/files/company_tickers.json"
CIK_TTL = 86400
FUTURES_GAP = 120
MAX_WORKERS = 8
SOURCE_HEALTH_FACTOR = 5  # a source with no good poll for 5 gaps is a health failure


def day_hours(ts: float) -> bool:
    """06:00 to 19:00 Central Time, weekdays: the SEC and the wires are awake."""
    t = datetime.fromtimestamp(ts, timezone.utc).astimezone(CT)
    return t.weekday() < 5 and 6 <= t.hour < 19


def gap_for(defn: feeds.SourceDef, ts: float) -> int:
    return defn.day if day_hours(ts) else defn.night


def is_due(defn: feeds.SourceDef, row, now: float) -> bool:
    return row is None or row["last_poll"] is None or now - row["last_poll"] >= gap_for(defn, now) - 1


def refresh_cik_map(store, fetcher: Fetcher, watch: watchsets.WatchSet, now: float) -> str | None:
    """Load the CIK map from the store; refresh it once a day. Return a failure text or None."""
    err = None
    stamp = float(store.meta("cik_ts", "0"))
    if now - stamp > CIK_TTL:
        try:
            data = json.loads(fetcher.get_text(CIK_URL))
            keep = {k: v for k, v in data.items() if (v.get("ticker") or "").upper() in watch.symbols}
            store.set_meta("cik_json", json.dumps(keep))
            store.set_meta("cik_ts", str(now))
        except (FetchError, ValueError, AttributeError):
            err = "MISSING: SEC company_tickers.json (CIK map not refreshed)"
    try:
        watchsets.load_cik_map(watch, json.loads(store.meta("cik_json", "{}")))
    except ValueError:
        pass
    return err


def _fetch(fetcher: Fetcher, defn: feeds.SourceDef):
    try:
        return defn, fetcher.get_text(defn.url), None
    except FetchError as e:
        return defn, None, str(e)


def poll_sources(store, engine: Engine, fetcher: Fetcher, watch, now: float, only: set[str] | None = None) -> dict:
    table = [d for d in feeds.source_table(watch.symbols) if only is None or d.id in only]
    due = [d for d in table if only is not None or is_due(d, store.poll_row(d.id), now)]
    summary = {"polled": [], "failures": [], "new_items": 0, "alerts": []}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(lambda d: _fetch(fetcher, d), due))
    batches: list[tuple[feeds.SourceDef, list[dict], str | None]] = []
    for defn, text, err in results:
        items: list[dict] = []
        if text is None and defn.id == "fj":  # backup: the public Telegram page
            try:
                text2 = fetcher.get_text(feeds.FJ_TG_URL)
                items, err = feeds.parse_fj_telegram(text2), None
            except (FetchError, SourceError) as e:
                err = f"{err}; backup {e}"
        elif text is not None:
            try:
                items = feeds.parse(defn, text)
            except SourceError as e:
                err = e.reason
            except Exception as e:  # noqa: BLE001 - one bad feed never stops the run
                err = f"parse error {type(e).__name__}"
        batches.append((defn, items, err))
    flat: list[tuple[dict, feeds.SourceDef]] = []
    for defn, items, err in batches:
        if store.poll_row(defn.id) is None:  # first poll of a source: an undated item is old news, not breaking news
            for i in items:
                if i.get("published") is None:
                    i["published"] = datetime.fromtimestamp(now - MAX_AGE - 60, timezone.utc)
        new = sum(1 for i in items if not store.has_key(i["key"]))
        store.record_poll(defn.id, now, err is None, len(items), new, err)
        summary["polled"].append({"source": defn.id, "items": len(items), "new": new, "error": err})
        if err:
            summary["failures"].append(f"{defn.id}: {err}")
        flat += [(i, defn) for i in items]
    # oldest first, so the earliest source of a story opens its cluster
    flat.sort(key=lambda p: (p[0]["published"].timestamp() if p[0].get("published") else now))
    for item, _defn in flat:
        summary["alerts"] += engine.ingest(item, now)
    summary["new_items"] = engine.stats["items"]
    return summary


def run_once(store, watch, fetcher: Fetcher, now: float, engine: Engine | None = None, only: set[str] | None = None,
             do_shock: bool = True) -> dict:
    engine = engine or Engine(store, watch)
    engine.reader = engine.reader or FilingReader(fetcher.get_text, store)  # its run limit starts here
    engine.doc_reader = engine.doc_reader or details.DocReader(fetcher.get_text)  # release bodies (owner 12-04)
    if engine.calendar_fn is None:
        engine.calendar_fn = calendar_date
    engine.defer_reads = True  # all feeds first, then the documents, oldest first
    cik_err = refresh_cik_map(store, fetcher, watch, now)
    out = poll_sources(store, engine, fetcher, watch, now, only)
    out["alerts"] += engine.read_pending(now)
    if cik_err:
        out["failures"].append(cik_err)
    out["shocks"] = []
    if do_shock and only is None:
        row = store.poll_row("futures_check")
        if row is None or row["last_poll"] is None or now - row["last_poll"] >= FUTURES_GAP - 1:
            shocks, fails = futures.check(fetcher, now)
            store.record_poll("futures_check", now, not fails, len(shocks), len(shocks), "; ".join(fails) or None)
            out["failures"] += fails
            for s in shocks:
                out["shocks"].append(s)
                out["alerts"] += engine.shock(s, now)
    out["alerts"] += engine.sweep(now)
    if int(now) % 3600 < 60:
        store.prune(now)
    store.commit()
    out["stats"] = dict(engine.stats)
    out["health"] = health(store, watch, now)
    return out


def calendar_date(symbol: str, today) -> str | None:
    """The next report date of a symbol from the earnings calendar (earnings.sqlite earnings_week), read only.
    Words like "Tue Dec 8 after the close". None when the calendar has no row on or after today."""
    import sqlite3
    from ..earnloop import store as earn_store
    path = earn_store.default_path()
    if not path.exists():
        return None
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2)
    try:
        rows = con.execute("SELECT report_date, report_time FROM earnings_week WHERE symbol=? AND report_date>=?",
                           (symbol, today.isoformat())).fetchall()
        row = min(rows, key=lambda r: r[0] or "9999") if rows else None
    except sqlite3.Error:
        return None
    finally:
        con.close()
    if not row or not row[0]:
        return None
    d = datetime.fromisoformat(row[0])
    when = {"BMO": " before the open", "AMC": " after the close"}.get((row[1] or "").upper(), "")
    return d.strftime("%a %b ") + str(d.day) + when


def health(store, watch, now: float) -> list[str]:
    """Sources with an error on the last poll, or no good poll for 5 gaps. Goes to Geass and bot-master, not to him."""
    bad = []
    for d in feeds.source_table(watch.symbols):
        row = store.poll_row(d.id)
        if row is None:
            continue
        gap = max(gap_for(d, now), 60)
        if row["error"]:
            bad.append(f"{d.id}: ERROR {row['error']}")
        elif row["last_ok"] is not None and now - row["last_ok"] > SOURCE_HEALTH_FACTOR * gap + 120:
            bad.append(f"{d.id}: STALE no good poll for {int(now - row['last_ok'])} s")
    return bad
