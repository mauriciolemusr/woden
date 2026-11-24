"""Replay: feed recorded items to a fresh in-memory engine at their `seen` times and count the alerts.

A replay file holds `watch` (held, watch, names, cik) and `cases`, each with `events` ({seen, item}) and `expect`
({alerts, max_delay_s}). The delay is the alert time minus the earliest public time of the case.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import watchsets
from .engine import Engine
from .store import Store

BUILTIN = Path(__file__).parent / "replay"


def load_file(name_or_path: str) -> dict:
    p = Path(name_or_path)
    if not p.exists():
        p = BUILTIN / (name_or_path if name_or_path.endswith(".json") else f"{name_or_path}.json")
    return json.loads(p.read_text(encoding="utf-8"))


def _watch(spec: dict) -> watchsets.WatchSet:
    w = watchsets.WatchSet(held=dict(spec.get("held") or {}), watch=set(spec.get("watch") or []),
                           names=dict(spec.get("names") or {}), cik={int(k): v for k, v in (spec.get("cik") or {}).items()})
    return w.build()


def _item(raw: dict) -> dict:
    item = {"text": "", "form": None, "items": [], "cik": None, "symbol": None, "halt": None, "url": None}
    item.update(raw)
    item["published"] = datetime.fromisoformat(raw["published"]) if raw.get("published") else None
    return item


def run_case(spec: dict, case: dict) -> dict:
    store = Store(":memory:")
    engine = Engine(store, _watch(spec), replay=True)
    events = sorted(case["events"], key=lambda e: e["seen"])
    first_public = min(datetime.fromisoformat(e["item"]["published"]).timestamp() for e in events)
    alerts, updates = [], []
    for ev in events:
        now = datetime.fromisoformat(ev["seen"]).timestamp()
        for a in engine.ingest(_item(ev["item"]), now) + engine.sweep(now):
            (alerts if a["kind"] == "alert" else updates).append(a)
    expect = case.get("expect") or {}
    delay = round(alerts[0]["alert_at"] - first_public, 1) if alerts else None
    ok = (len(alerts) == expect.get("alerts", 1)) and (delay is not None and delay <= expect.get("max_delay_s", 180)
                                                       if alerts else expect.get("alerts", 1) == 0)
    store.close()
    return {
        "case": case["name"], "alerts": len(alerts), "updates": [u["kind"] for u in updates], "delay_s": delay,
        "max_delay_s": expect.get("max_delay_s"), "pass": bool(ok),
        "alert_text": alerts[0]["text"] if alerts else None,
        "alert_confirmed": alerts[0]["confirmed"] if alerts else None,
    }


def run(name_or_path: str) -> dict:
    data = load_file(name_or_path)
    results = [run_case(data["watch"], c) for c in data["cases"]]
    return {"file": name_or_path, "cases": results, "pass": all(r["pass"] for r in results)}
