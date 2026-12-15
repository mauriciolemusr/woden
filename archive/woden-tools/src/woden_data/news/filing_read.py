"""Fetch an SEC filing and read it, inside hard time limits. One reader = one watcher run.

Limits: REQUEST_LIMIT seconds per request (wall clock), RUN_BUDGET seconds for all reads of a run, MAX_CALLS requests a
run, and no read after RUN_LIMIT seconds from the start of the run. A limit of the RUN raises `Deferred`: the filing
stays pending and the next run reads it. A failed request or an unreadable document is final: HELD, no retry.
A filing is read one time: the store keeps the result by accession, and the parsed Form 4 files.
"""

from __future__ import annotations

import json
import re
import threading
import time
from urllib.parse import urljoin

from ..sources import form4
from ..sources.news_http import FetchError
from . import filing_rules as rules

REQUEST_LIMIT = 6.0
RUN_BUDGET = 15.0
RUN_LIMIT = 35.0  # the command timeout is 52 s: reads stop well before it
MAX_CALLS = 12
MIN_LEFT = 1.0
MAX_OTHER_FORM4 = 8  # other Form 4 files read for "other insiders, same day"

SEC = "https://www.sec.gov"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FORM4_TXT = "https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{accn}.txt"
READ_FORMS = ("8-K", "8-K/A")
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_HREF = re.compile(r'href="([^"]+)"', re.I)


class Deferred(Exception):
    """This run reached a limit. The filing is read next run."""


def primary_document(index_html: str, form: str) -> str | None:
    """The URL of the main document on a filing index page: the row whose Type is the form."""
    for row in _ROW.findall(index_html):
        cells = _CELL.findall(row)
        if len(cells) < 4 or re.sub(r"<[^>]+>|&nbsp;", "", cells[3]).strip().upper() != form.upper():
            continue
        href = _HREF.search(cells[2])
        if not href:
            continue
        url = urljoin(SEC, href.group(1).replace("/ix?doc=", ""))
        if url.startswith(SEC + "/Archives/") and url.lower().endswith((".htm", ".html")):
            return url
    return None


def _form4_extra(text: str) -> tuple[str, bool]:
    remarks = re.search(r"<remarks>(.*?)</remarks>", text, re.S)
    planned = re.search(r"<aff10b5One>\s*(1|true)\s*</aff10b5One>", text, re.I) is not None
    return (remarks.group(1).strip() if remarks else ""), planned


class FilingReader:
    def __init__(self, get_text, store, monotonic=time.monotonic, run_limit: float = RUN_LIMIT):
        self._get, self.store, self._mono = get_text, store, monotonic
        self._end = monotonic() + run_limit
        self._budget_end: float | None = None
        self._submissions: dict[int, dict] = {}
        self.calls = 0

    # ---- one request, with a wall clock limit -----------------------------------------------------------------
    def fetch(self, url: str) -> str:
        now = self._mono()
        if self._budget_end is None:
            self._budget_end = min(now + RUN_BUDGET, self._end)
        left = self._budget_end - now
        if left < MIN_LEFT or self.calls >= MAX_CALLS:
            raise Deferred()
        limit = min(REQUEST_LIMIT, left)
        self.calls += 1
        box: dict = {}

        def work():
            try:
                box["text"] = self._get(url)
            except Exception as e:  # noqa: BLE001 - carried to the caller below
                box["error"] = e

        # a socket timeout does not bound a slow reply; a daemon thread with a join does
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        thread.join(limit)
        if thread.is_alive():
            if limit < REQUEST_LIMIT:
                raise Deferred()
            raise FetchError(f"no reply from SEC in {REQUEST_LIMIT:g} s")
        if "error" in box:
            e = box["error"]
            raise e if isinstance(e, FetchError) else FetchError(f"request failed ({type(e).__name__})")
        return box["text"]

    # ---- read ---------------------------------------------------------------------------------------------------
    def read(self, filing: dict, company: str) -> rules.Reading:
        """`filing`: {key, form, url, cik, doc_url}. Raises Deferred. Every other failure is a HELD reading."""
        form = (filing.get("form") or "").upper()
        if form not in READ_FORMS and form != "4":
            return rules.Reading(rules.HELD, f"the watcher does not read form {form or '?'}")
        url = filing.get("url") or ""
        if not url.endswith("-index.htm"):
            return rules.Reading(rules.HELD, "no filing index link")
        try:
            if form == "4":
                return self._read_form4(filing)
            doc_url = filing.get("doc_url")
            if not doc_url:
                doc_url = primary_document(self.fetch(url), form)
                if doc_url is None:
                    return rules.Reading(rules.HELD, f"no {form} .htm document on the filing index page")
                self.store.set_filing(filing["key"], doc_url=doc_url)
            return rules.read_8k(self.fetch(doc_url), company)
        except Deferred:
            raise
        except FetchError as e:
            return rules.Reading(rules.HELD, f"fetch failed: {e}")
        except Exception as e:  # noqa: BLE001 - an unreadable document never stops the run and never alerts
            return rules.Reading(rules.HELD, f"could not read the document ({type(e).__name__})")

    def _form4_file(self, accn: str, cik: int, url: str) -> dict:
        hit = self.store.form4_doc(accn)
        if hit is not None:
            return hit
        text = self.fetch(url)
        _filed, rows = form4.parse_filing(text, accn, cik)
        remarks, planned = _form4_extra(text)
        issuer = re.search(r"<issuerCik>\s*(\d+)\s*</issuerCik>", text)
        doc = {"rows": rows, "remarks": remarks, "planned": planned, "issuer_cik": int(issuer.group(1)) if issuer else None}
        if issuer:
            self.store.put_form4_doc(accn, doc, time.time())
        return doc

    def _read_form4(self, filing: dict) -> rules.Reading:
        accn = filing["key"].split(":", 1)[-1]
        cik = int(filing["cik"])
        own = self._form4_file(accn, cik, filing["url"].replace("-index.htm", ".txt"))
        if own["issuer_cik"] != cik:
            return rules.Reading(rules.HELD, "the Form 4 XML is missing or names another company")
        if not rules.trades(own["rows"]):
            return rules.Reading(rules.ROUTINE, "Form 4 with no open-market buy or sale (grant, exercise, tax or gift)")
        event, fact, dates = rules.form4_facts(own["rows"], own["remarks"], own["planned"])
        if not all(dates):
            return rules.Reading(rules.HELD, "Form 4 trade without a date")
        others, skipped = self._same_day(cik, accn, dates, {r.get("insider") for r in own["rows"]})
        line = rules.form4_line(fact, rules.others_line(others, dates, skipped))
        return rules.Reading(rules.EVENT, "Form 4 open-market trade", event, None, line)

    def _same_day(self, cik: int, accn: str, dates: set[str], owners: set) -> tuple[list, int]:
        """Other Form 4 files of this company that can hold a trade on the same date(s)."""
        recent = self._submissions.get(cik)
        if recent is None:
            recent = json.loads(self.fetch(SUBMISSIONS.format(cik=cik)))["filings"]["recent"]
            self._submissions[cik] = recent
        picks = []
        for i, form in enumerate(recent["form"]):
            other = recent["accessionNumber"][i]
            period = recent["reportDate"][i]  # the earliest trade date of that filing
            if form == "4" and other != accn and recent["filingDate"][i] >= min(dates) and period and period <= max(dates):
                picks.append((period not in dates, other))
        picks.sort()
        docs = []
        for _late, other in picks[:MAX_OTHER_FORM4]:
            doc = self._form4_file(other, cik, FORM4_TXT.format(cik=cik, nodash=other.replace("-", ""), accn=other))
            if doc["issuer_cik"] == cik and doc["rows"]:
                docs.append(doc)
        return [(d["rows"], d["remarks"]) for d in docs if d["rows"][0].get("insider") not in owners], max(0, len(picks) - MAX_OTHER_FORM4)
