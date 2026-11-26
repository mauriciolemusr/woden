"""Fake SEC documents for news tests: an index page and a main 8-K document per filing. No network."""

from woden_data.news.filing_read import FilingReader
from woden_data.sources.news_http import FetchError

NVDA_RESIGNED = ("5.02", "On November 24, 2026, Jensen Huang resigned as Chief Executive Officer of the Company.")


def filing_url(key: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/1/{key}/{key}-index.htm"


def doc_url(key: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/1/{key}/{key}-main.htm"


def index_page(key: str, form: str = "8-K") -> str:
    href = doc_url(key).removeprefix("https://www.sec.gov")
    return f'<table><tr><td>1</td><td>{form}</td><td><a href="/ix?doc={href}">main.htm</a></td><td>{form}</td><td>1</td></tr></table>'


def eight_k(*sections: tuple[str, str]) -> str:
    """sections: (item code, text)."""
    body = "".join(f"<p>Item {code} Heading.</p><p>{text}</p>" for code, text in sections)
    return f"<html><body>{body}<p>SIGNATURES</p></body></html>"


def pages(docs: dict[str, tuple]) -> dict[str, str]:
    """{key: (code, text)} or {key: ((code, text), ...)} -> {URL: page}."""
    out = {}
    for key, sections in docs.items():
        if isinstance(sections[0], str):
            sections = (sections,)
        out[filing_url(key)] = index_page(key)
        out[doc_url(key)] = eight_k(*sections)
    return out


def attach(engine, docs: dict[str, tuple]):
    """Give the engine a reader that serves these documents. Return the reader."""
    served = pages(docs)

    def get(url):
        if url not in served:
            raise FetchError("HTTP 404 from test")
        return served[url]

    engine.reader = FilingReader(get, engine.store)
    return engine.reader
