"""Replay: feed recorded items to a fresh in-memory engine at their `seen` times and count the alerts.

A replay file holds `watch` (held, watch, names, cik) and `cases`, each with `events` ({seen, item}) and `expect`
({alerts, max_delay_s}). The delay is the alert time minus the earliest public time of the case.
`docs` (URL -> text, or {"file": name beside the replay file}) are the SEC documents that the filing reader gets.
A URL that is not in `docs` fails like a dead link, so its filing is held.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import watchsets
from ..sources.news_http import FetchError
from . import details
from .engine import Engine
from .filing_read import FilingReader
from .store import Store

BUILTIN = Path(__file__).parent / "replay"


def load_file(name_or_path: str) -> dict:
    p = Path(name_or_path)
    if not p.exists():
        p = BUILTIN / (name_or_path if name_or_path.endswith(".json") else f"{name_or_path}.json")
    data = json.loads(p.read_text(encoding="utf-8"))
    data["docs"] = {url: (p.parent / d["file"]).read_text(encoding="utf-8") if isinstance(d, dict) else d
                    for url, d in (data.get("docs") or {}).items()}
    return data


def _docs_get(docs: dict):
    def get(url: str) -> str:
        if url not in docs:
            raise FetchError("not in the replay documents")
        return docs[url]
    return get


def _watch(spec: dict) -> watchsets.WatchSet:
    w = watchsets.WatchSet(held=dict(spec.get("held") or {}), watch=set(spec.get("watch") or []),
                           names=dict(spec.get("names") or {}), cik={int(k): v for k, v in (spec.get("cik") or {}).items()})
    return w.build()


def _item(raw: dict) -> dict:
    item = {"text": "", "form": None, "items": [], "cik": None, "symbol": None, "halt": None, "url": None}
    item.update(raw)
    item["published"] = datetime.fromisoformat(raw["published"]) if raw.get("published") else None
    return item


def run_case(spec: dict, case: dict, docs: dict | None = None) -> dict:
    store = Store(":memory:")
    engine = Engine(store, _watch(spec), replay=True)
    get = _docs_get(docs or {})
    cal = spec.get("calendar") or {}
    engine.calendar_fn = lambda sym, _today: cal.get(sym)
    events = sorted(case["events"], key=lambda e: e["seen"])
    first_public = min(datetime.fromisoformat(e["item"]["published"]).timestamp() for e in events)
    alerts, updates = [], []
    for ev in events:
        now = datetime.fromisoformat(ev["seen"]).timestamp()
        engine.reader = FilingReader(get, store)  # one reader per run, like the live watcher
        engine.doc_reader = details.DocReader(get)  # release pages come from `docs` too
        for a in engine.ingest(_item(ev["item"]), now) + engine.sweep(now):
            (alerts if a["kind"] == "alert" else updates).append(a)
    expect = case.get("expect") or {}
    delay = round(alerts[0]["alert_at"] - first_public, 1) if alerts else None
    ok = (len(alerts) == expect.get("alerts", 1)) and (delay is not None and delay <= expect.get("max_delay_s", 180)
                                                       if alerts else expect.get("alerts", 1) == 0)
    if "updates" in expect:
        ok = ok and len(updates) == expect["updates"]
    for want in expect.get("text_has") or []:  # words the alert must carry (owner 12-04: the release date)
        ok = ok and bool(alerts) and want in alerts[0]["text"]
    for bad in expect.get("text_lacks") or []:
        ok = ok and not any(bad in a["text"] for a in alerts)
    filings = [{"symbol": r["symbol"], "form": r["form"], "outcome": r["outcome"], "event": r["event"], "reason": r["reason"]}
               for r in store.filings_since(0)]
    store.close()
    return {
        "case": case["name"], "alerts": len(alerts), "updates": [u["kind"] for u in updates], "delay_s": delay,
        "max_delay_s": expect.get("max_delay_s"), "pass": bool(ok),
        "alert_text": alerts[0]["text"] if alerts else None,
        "alert_confirmed": alerts[0]["confirmed"] if alerts else None, "filings": filings,
    }


def run(name_or_path: str) -> dict:
    data = load_file(name_or_path)
    results = [run_case(data["watch"], c, data["docs"]) for c in data["cases"]]
    return {"file": name_or_path, "cases": results, "pass": all(r["pass"] for r in results)}
