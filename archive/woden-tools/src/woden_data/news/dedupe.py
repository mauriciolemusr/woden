"""Dedupe: exact key, title similarity, cluster key. Design deep-b section 6.

Exact key: SEC accession, Bluesky URI, Telegram `channel/msg_id`, normalized URL (set by each parser).
Cluster key: name + event type (a 6-hour window is applied by the store). Title similarity ignores wire marks.
"""

from __future__ import annotations

import re

_MARKS = re.compile(r"^\s*(breaking|just in|update \d*|alert|‼️?|❗)\s*[:\-–!]*\s*", re.I)
_SUFFIX = re.compile(r"\s*[-|–]\s*(reuters|ap|bloomberg|wsj|cnbc|ft|fj|financialjuice|marketwatch|the wall street journal).*$", re.I)
_WORDS = re.compile(r"[a-z0-9$%.]+")
STOP = frozenset(
    "a an the of to in on at for and or by as is are was were be with from that this its it new says said say after "
    "over into than will has have had not but about up out".split()
)


def normalize(title: str) -> str:
    t = (title or "").strip()
    for _ in range(2):
        t = _MARKS.sub("", t)
    t = _SUFFIX.sub("", t)
    return " ".join(_WORDS.findall(t.lower()))


def tokens(title: str) -> frozenset[str]:
    return frozenset(w for w in normalize(title).split() if w not in STOP)


def token_set_ratio(a: str, b: str) -> float:
    """Jaccard of the word sets (0 to 1). 0.8 or more = the same story."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def overlap(a: str, b: str) -> float:
    """Shared words over the shorter set (0 to 1). A short relay line and a longer headline can still agree."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def same_story(a: str, b: str) -> bool:
    return token_set_ratio(a, b) >= 0.8


def cluster_key(name: str, event: str) -> str:
    return f"{name}:{event}"
