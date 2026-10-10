"""What a command gets (`Context`) and what it returns (`Result`).

A command module has `run(args, ctx) -> Result`. See `docs/woden-data-core.md`.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from . import clock, output
from .cache import Cache
from .deadline import Deadline
from .http import Client


@dataclass
class Result:
    data: Any
    warnings: list[str] = field(default_factory=list)
    missing: list = field(default_factory=list)  # any item here makes the result partial (exit 10)
    extra: dict = field(default_factory=dict)  # more top-level envelope keys


@dataclass
class CacheInfo:
    hit: bool
    fetched_at: datetime

    def to_dict(self) -> dict:
        return {"hit": self.hit, "fetchedAt": output.iso_ny(self.fetched_at)}


class Context:
    """The small interface a command uses: deadline, HTTP client, cache, clock."""

    clock = clock

    def __init__(self, deadline: Deadline, http: Client, cache: Cache, no_cache: bool = False):
        self.deadline = deadline
        self.http = http
        self.cache = cache
        self.no_cache = no_cache

    def now(self) -> datetime:
        return clock.now()

    def fetch(
        self,
        url: str,
        params: dict | None = None,
        *,
        source: str,
        ttl: float,
        expect: str = "json",
        accept: str | None = None,
    ) -> tuple[Any, CacheInfo]:
        """GET with the response cache. Return (body or parsed JSON, CacheInfo).

        A cached reply younger than `ttl` seconds is used unless `--no-cache` was given.
        A fresh reply is always stored.
        """
        key = url + ("?" + urlencode(sorted((params or {}).items())) if params else "")
        key = f"{expect}:{key}"
        if not self.no_cache:
            hit = self.cache.get_response(key, ttl, self.now())
            if hit is not None:
                body, fetched = hit
                return (json.loads(body) if expect == "json" else body), CacheInfo(True, fetched)
        data = self.http.get(url, params, expect=expect, accept=accept)
        fetched = self.now()
        self.cache.put_response(key, source, json.dumps(data) if expect == "json" else data, fetched)
        return data, CacheInfo(False, fetched)
