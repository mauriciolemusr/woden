"""What the watcher did with each filing it did not alert on. No network.

    python -m woden_data.news.review                 filings HELD for review (not sent), last 3 days
    python -m woden_data.news.review --all --days 7  every filing read: event, routine, held, pending
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from .engine import ct_hm
from .store import Store


def rows(store: Store, since: float, every: bool = False) -> list[dict]:
    out = []
    for r in store.filings_since(since):
        if every or r["outcome"] == "held":
            out.append({"symbol": r["symbol"], "form": r["form"], "outcome": r["outcome"], "reason": r["reason"],
                        "event": r["event"], "fact": r["fact"], "filed": ct_hm(r["published_at"]), "url": r["url"]})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--all", action="store_true", help="every outcome, not only held")
    ap.add_argument("--db", metavar="PATH", help="store file (default var/news_watch.sqlite)")
    args = ap.parse_args(argv)
    store = Store(args.db)
    try:
        found = rows(store, time.time() - args.days * 86400, args.all)
    finally:
        store.close()
    sys.stdout.write(json.dumps({"filings": found, "count": len(found)}, ensure_ascii=True, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
