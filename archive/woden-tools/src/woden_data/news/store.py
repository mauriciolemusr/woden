"""News store: SQLite in its own file (var/news_watch.sqlite). Items, clusters, per-source first-seen times, alerts, polls.

Times are epoch seconds (UTC). `first_seen` per source and cluster ranks the sources by lead time after 2 weeks.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

from .. import config

ENV_DB = "WODEN_NEWS_DB"
KEEP_DAYS = 14

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, source TEXT NOT NULL, family TEXT NOT NULL, title TEXT NOT NULL,
  url TEXT, published_at REAL, first_seen_at REAL NOT NULL, tickers TEXT NOT NULL DEFAULT '[]',
  tags TEXT NOT NULL DEFAULT '[]', market TEXT NOT NULL DEFAULT '[]', sub TEXT, form TEXT, codes TEXT NOT NULL DEFAULT '[]',
  cluster_id INTEGER, dup_of INTEGER);
CREATE INDEX IF NOT EXISTS items_seen ON items(first_seen_at);
CREATE INDEX IF NOT EXISTS items_cluster ON items(cluster_id);
CREATE TABLE IF NOT EXISTS clusters(
  id INTEGER PRIMARY KEY, key TEXT NOT NULL, name TEXT NOT NULL, event TEXT NOT NULL, sub TEXT,
  first_seen REAL NOT NULL, last_seen REAL NOT NULL, first_public REAL, state TEXT NOT NULL DEFAULT 'open',
  alerted_at REAL, alert_kind TEXT, confirmed INTEGER NOT NULL DEFAULT 0, alert_sub TEXT, title TEXT);
CREATE INDEX IF NOT EXISTS clusters_key ON clusters(key, first_seen);
CREATE TABLE IF NOT EXISTS cluster_sources(
  cluster_id INTEGER NOT NULL, source TEXT NOT NULL, family TEXT NOT NULL, first_seen REAL NOT NULL, published REAL,
  PRIMARY KEY(cluster_id, source));
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, cluster_id INTEGER NOT NULL, name TEXT NOT NULL, event TEXT NOT NULL, kind TEXT NOT NULL,
  sent_at REAL NOT NULL, first_public REAL, confirmed INTEGER NOT NULL, text TEXT, replay INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS alerts_name ON alerts(name, event, sent_at);
CREATE TABLE IF NOT EXISTS polls(
  source TEXT PRIMARY KEY, last_poll REAL, last_ok REAL, last_count INTEGER, last_new REAL, error TEXT);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
-- one row per filing of a watched name, by accession. outcome: pending | event | routine | held (held = not sent, review it)
CREATE TABLE IF NOT EXISTS filing_reads(
  key TEXT PRIMARY KEY, symbol TEXT NOT NULL, form TEXT, cik INTEGER, url TEXT, title TEXT, source TEXT NOT NULL,
  published_at REAL NOT NULL, outcome TEXT NOT NULL DEFAULT 'pending', reason TEXT, event TEXT, sub TEXT, fact TEXT,
  doc_url TEXT, read_at REAL);
CREATE TABLE IF NOT EXISTS form4_docs(accn TEXT PRIMARY KEY, body TEXT NOT NULL, read_at REAL NOT NULL);
"""


def db_path() -> Path:
    override = os.environ.get(ENV_DB)
    return Path(override) if override else config.ROOT / "var" / "news_watch.sqlite"


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else db_path()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), timeout=config.DB_BUSY_TIMEOUT)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.commit()
        self.db.close()
        self.unlock()

    # ---- one run at a time ------------------------------------------------------------------------------------
    def try_lock(self, stale_after: float = 120.0) -> bool:
        """Take the run lock (a file beside the store). False when another run holds it. A lock older than `stale_after` s is stale."""
        if str(self.path) == ":memory:":
            return True
        lock = self.path.with_suffix(".lock")
        for _ in range(2):
            try:
                os.close(os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                self._lock = lock
                return True
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > stale_after:
                        lock.unlink()
                        continue
                except OSError:
                    pass
                return False
        return False

    def unlock(self) -> None:
        lock = getattr(self, "_lock", None)
        if lock is not None:
            try:
                lock.unlink()
            except OSError:
                pass
            self._lock = None

    def commit(self) -> None:
        self.db.commit()

    # ---- meta / polls ---------------------------------------------------------------------------------------
    def meta(self, k: str, default=None):
        r = self.db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default

    def set_meta(self, k: str, v: str) -> None:
        self.db.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))

    def poll_row(self, source: str):
        return self.db.execute("SELECT * FROM polls WHERE source=?", (source,)).fetchone()

    def record_poll(self, source: str, now: float, ok: bool, count: int, new: int, error: str | None) -> None:
        old = self.poll_row(source)
        last_new = now if new else (old["last_new"] if old else None)
        last_ok = now if ok else (old["last_ok"] if old else None)
        self.db.execute(
            "INSERT INTO polls(source,last_poll,last_ok,last_count,last_new,error) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(source) DO UPDATE SET last_poll=excluded.last_poll,last_ok=excluded.last_ok,"
            "last_count=excluded.last_count,last_new=excluded.last_new,error=excluded.error",
            (source, now, last_ok, count, last_new, error),
        )

    # ---- items ----------------------------------------------------------------------------------------------
    def has_key(self, key: str) -> bool:
        return self.db.execute("SELECT 1 FROM items WHERE key=?", (key,)).fetchone() is not None

    def add_item(self, item: dict, now: float, tickers, tags, market, sub, cluster_id, dup_of=None) -> int:
        pub = item["published"].timestamp() if item.get("published") else None
        cur = self.db.execute(
            "INSERT INTO items(key,source,family,title,url,published_at,first_seen_at,tickers,tags,market,sub,form,codes,"
            "cluster_id,dup_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (item["key"], item["source"], item["family"], item["title"], item.get("url"), pub, now,
             json.dumps(list(tickers)), json.dumps(list(tags)), json.dumps(list(market)), sub, item.get("form"),
             json.dumps(item.get("items") or []), cluster_id, dup_of),
        )
        return cur.lastrowid

    def recent_items(self, since: float, limit: int = 20000):
        rows = self.db.execute("SELECT * FROM items WHERE first_seen_at>=?", (since,)).fetchall()
        return sorted(rows, key=lambda r: -r["first_seen_at"])[:limit]

    def tag_filing_item(self, key: str, event: str, sub, cluster_id: int) -> None:
        self.db.execute("UPDATE items SET tags=?, sub=?, cluster_id=? WHERE key=?", (json.dumps([event]), sub, cluster_id, key))

    # ---- filings (read by accession) ------------------------------------------------------------------------
    def add_filing(self, item: dict, symbol: str) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO filing_reads(key,symbol,form,cik,url,title,source,published_at) VALUES(?,?,?,?,?,?,?,?)",
            (item["key"], symbol, item.get("form"), item.get("cik"), item.get("url"), item["title"], item["source"],
             item["published"].timestamp()))

    def filing(self, key: str):
        return self.db.execute("SELECT * FROM filing_reads WHERE key=?", (key,)).fetchone()

    def set_filing(self, key: str, **fields) -> None:
        cols = ",".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE filing_reads SET {cols} WHERE key=?", (*fields.values(), key))

    def pending_filings(self):
        rows = self.db.execute("SELECT * FROM filing_reads WHERE outcome='pending'").fetchall()
        return sorted(rows, key=lambda r: r["published_at"])

    def filings_since(self, since: float):
        rows = self.db.execute("SELECT * FROM filing_reads WHERE published_at>=?", (since,)).fetchall()
        return sorted(rows, key=lambda r: r["published_at"])

    def form4_doc(self, accn: str) -> dict | None:
        r = self.db.execute("SELECT body FROM form4_docs WHERE accn=?", (accn,)).fetchone()
        return json.loads(r["body"]) if r else None

    def put_form4_doc(self, accn: str, doc: dict, now: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO form4_docs(accn,body,read_at) VALUES(?,?,?)", (accn, json.dumps(doc), now))

    # ---- clusters -------------------------------------------------------------------------------------------
    def open_cluster(self, key: str, since: float):
        rows = self.clusters_in_window(key, since)
        return rows[0] if rows else None

    def clusters_in_window(self, key: str, since: float):
        """Clusters with this key first seen since `since`, newest first."""
        rows = self.db.execute("SELECT * FROM clusters WHERE key=? AND first_seen>=?", (key, since)).fetchall()
        return sorted(rows, key=lambda r: -r["first_seen"])

    def new_cluster(self, key: str, name: str, event: str, sub, now: float, first_public, title: str) -> int:
        cur = self.db.execute(
            "INSERT INTO clusters(key,name,event,sub,first_seen,last_seen,first_public,title) VALUES(?,?,?,?,?,?,?,?)",
            (key, name, event, sub, now, now, first_public, title))
        return cur.lastrowid

    def touch_cluster(self, cid: int, now: float, first_public=None) -> None:
        self.db.execute(
            "UPDATE clusters SET last_seen=?, first_public=CASE WHEN ? IS NOT NULL AND (first_public IS NULL OR ? < first_public)"
            " THEN ? ELSE first_public END WHERE id=?", (now, first_public, first_public, first_public, cid))

    def cluster(self, cid: int):
        return self.db.execute("SELECT * FROM clusters WHERE id=?", (cid,)).fetchone()

    def set_cluster(self, cid: int, **fields) -> None:
        cols = ",".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE clusters SET {cols} WHERE id=?", (*fields.values(), cid))

    def add_cluster_source(self, cid: int, source: str, family: str, now: float, published) -> bool:
        cur = self.db.execute(
            "INSERT OR IGNORE INTO cluster_sources(cluster_id,source,family,first_seen,published) VALUES(?,?,?,?,?)",
            (cid, source, family, now, published))
        return cur.rowcount == 1

    def cluster_sources(self, cid: int):
        rows = self.db.execute("SELECT * FROM cluster_sources WHERE cluster_id=?", (cid,)).fetchall()
        return sorted(rows, key=lambda r: r["first_seen"])

    def cluster_items(self, cid: int):
        rows = self.db.execute("SELECT * FROM items WHERE cluster_id=?", (cid,)).fetchall()
        return sorted(rows, key=lambda r: r["first_seen_at"])

    def pending_clusters(self):
        return self.db.execute("SELECT * FROM clusters WHERE state='pending'").fetchall()

    # ---- alerts ---------------------------------------------------------------------------------------------
    def last_alert(self, name: str, event: str, since: float):
        rows = self.db.execute(
            "SELECT * FROM alerts WHERE name=? AND event=? AND kind='alert' AND sent_at>=?", (name, event, since)).fetchall()
        return max(rows, key=lambda r: r["sent_at"]) if rows else None

    def add_alert(self, cid: int, name: str, event: str, kind: str, sent_at: float, first_public, confirmed: bool,
                  text: str, replay: bool = False) -> int:
        cur = self.db.execute(
            "INSERT INTO alerts(cluster_id,name,event,kind,sent_at,first_public,confirmed,text,replay) VALUES(?,?,?,?,?,?,?,?,?)",
            (cid, name, event, kind, sent_at, first_public, int(confirmed), text, int(replay)))
        return cur.lastrowid

    def alerts_between(self, start: float, end: float, replay: bool = False):
        rows = self.db.execute(
            "SELECT * FROM alerts WHERE sent_at>=? AND sent_at<? AND replay=?", (start, end, int(replay))).fetchall()
        return sorted(rows, key=lambda r: r["sent_at"])

    # ---- housekeeping ---------------------------------------------------------------------------------------
    def prune(self, now: float, days: int = KEEP_DAYS) -> int:
        cutoff = now - days * 86400
        n = self.db.execute("DELETE FROM items WHERE first_seen_at<?", (cutoff,)).rowcount
        self.db.execute("DELETE FROM filing_reads WHERE published_at<?", (cutoff,))
        self.db.execute("DELETE FROM form4_docs WHERE read_at<?", (cutoff,))
        self.db.execute("DELETE FROM cluster_sources WHERE cluster_id IN (SELECT id FROM clusters WHERE last_seen<?)", (cutoff,))
        self.db.execute("DELETE FROM clusters WHERE last_seen<? AND id NOT IN (SELECT cluster_id FROM alerts)", (cutoff,))
        return n

    def counts(self) -> dict:
        return {t: self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("items", "clusters", "cluster_sources", "alerts", "polls")}
