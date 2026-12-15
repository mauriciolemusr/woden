"""The ONLY place in `woden_data` that imports `woden_etrade`. Read only, GET only, no login.

`card` asks one question here: what does E*TRADE give as the next earnings date of a symbol?
`unusual-options` reads option chains here (expirations and chains, read only).
The answer is a `Reply`. This module never prints and never holds a secret: the only values
it returns are a date, a status word and a short safe reason.

Rules:
- It looks at the stored token first (`token_state`). It calls E*TRADE only when the token is ACTIVE.
- An idle token is not a dead token. When the state is IDLE_RISK, `token_state` renews it once
  (one GET, no browser) and reports ACTIVE. If the renew fails, the state stays IDLE_RISK and
  `etrade_line()` says why. It never calls `login` and never renews a DEAD or missing token.
- `etrade_line()` gives one word line for any output: `etrade: OK`, `etrade: RENEWED` or `etrade: DOWN (<reason>)`.
  A consumer prints it, so a broker outage is never a silent blank.
- The `woden_etrade` modules are imported inside the functions, so `--no-etrade` costs nothing.
"""

import re
from dataclasses import dataclass, field
import datetime as dt
from urllib.parse import urlsplit

ACTIVE = "ACTIVE"
DATE_FORMAT = "%m/%d/%Y"  # E*TRADE: "11/05/2026"
MAX_SECONDS = 25.0  # one quote call; the retries stay inside this
_NUMERIC = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")


@dataclass
class Reply:
    status: str  # "ok" or "error"
    date: dt.date | None = None
    raw: str | None = None  # the date text as E*TRADE sent it (a date only, no secret)
    quote_status: str | None = None  # REALTIME, DELAYED, ...
    reason: str | None = None
    requests: int = 0
    host: str | None = None


RENEW_SECONDS = 15.0  # one renew call
_note: dict = {"renewed": False, "reason": None, "state": None}


def _stored_state() -> str:
    """The state of the stored token. Reads the keyring only; no network call."""
    try:
        from woden_etrade import tokens

        return tokens.state_of(tokens.load())
    except Exception:  # the message of a keyring error is never printed
        return "NO_TOKEN"


def renew_token(seconds: float = RENEW_SECONDS) -> tuple[bool, str | None]:
    """One renew call. Never raises. Return (renewed, short reason when it failed)."""
    try:
        from woden_etrade.deadline import Deadline
        from woden_etrade.errors import ETradeError
        from woden_etrade.http import Client

        try:
            with Client(Deadline(max(1.0, seconds))) as client:
                client.renew()
            return True, None
        except ETradeError as error:
            return False, error.reason
    except Exception as error:  # a broken import or an odd reply
        return False, f"renew failed ({type(error).__name__})"


def token_state() -> str:
    """ACTIVE, IDLE_RISK, DEAD or NO_TOKEN.

    IDLE_RISK triggers one renew call: an idle token is alive and one GET fixes it. A good renew
    gives ACTIVE. A keyring failure counts as NO_TOKEN: the card then skips the E*TRADE check.
    """
    state = _stored_state()
    _note.update(renewed=False, reason=None, state=state)
    if state == "IDLE_RISK":
        renewed, reason = renew_token()
        if renewed:
            _note.update(renewed=True, state=ACTIVE)
            return ACTIVE
        _note["reason"] = reason
    return state


def etrade_line() -> str:
    """`etrade: OK | RENEWED | DOWN (<reason>)` for the last `token_state` call (it runs one if none yet)."""
    if _note["state"] is None:
        token_state()
    state = _note["state"]
    if state == ACTIVE:
        return "etrade: RENEWED" if _note["renewed"] else "etrade: OK"
    reason = _note["reason"] or {
        "DEAD": "token expired at midnight New York; a login is needed",
        "NO_TOKEN": "no token stored; a login is needed",
        "IDLE_RISK": "token idle and the renew failed",
    }.get(state, state)
    return f"etrade: DOWN ({reason})"


def parse_date(text) -> dt.date | None:
    """Parse the E*TRADE date format. An empty or odd text gives None."""
    if not isinstance(text, str) or not _NUMERIC.fullmatch(text.strip()):
        return None
    try:
        return dt.datetime.strptime(text.strip(), DATE_FORMAT).date()
    except ValueError:
        return None


class _Counting:
    """Counts the requests of the E*TRADE session. The counts hold no URL."""

    def __init__(self, inner):
        self._inner = inner
        self.count = 0

    def get(self, *args, **kwargs):
        self.count += 1
        return self._inner.get(*args, **kwargs)

    def close(self):
        self._inner.close()


def next_earning_date(symbol: str, seconds: float) -> Reply:
    """One `quotes` call for `symbol`. Never raises: a failure is `Reply("error", reason=...)`."""
    counter = None
    host = None
    try:
        from woden_etrade import api, config
        from woden_etrade.deadline import Deadline
        from woden_etrade.errors import ETradeError
        from woden_etrade.http import Client

        host = urlsplit(config.BASE_URL).hostname
        try:
            with Client(Deadline(max(1.0, min(seconds, MAX_SECONDS)))) as client:
                counter = client.session = _Counting(client.session)
                result = api.quotes(client, [etrade_symbol(symbol)])
        except ETradeError as error:
            return Reply("error", reason=error.reason, requests=counter.count if counter else 0, host=host)
        sent = counter.count
        quotes = result.data.get("quotes") if isinstance(result.data, dict) else None
        if not quotes:
            return Reply("error", reason=f"E*TRADE returned no quote for {symbol}", requests=sent, host=host)
        item = quotes[0]
        detail = item.get("All") if isinstance(item.get("All"), dict) else {}
        raw = detail.get("nextEarningDate")
        raw = raw.strip() if isinstance(raw, str) else None
        return Reply(
            "ok", parse_date(raw), raw or None, item.get("quoteStatus"),
            "unreadable nextEarningDate" if raw and parse_date(raw) is None else None, sent, host,
        )
    except Exception as error:  # a broken import or an odd reply; the message may hold a path or a key name
        return Reply("error", reason=f"E*TRADE check failed ({type(error).__name__})",
                     requests=counter.count if counter else 0, host=host)


@dataclass
class ChainReply:
    """Option chains of one symbol. `expiries` holds the chains read before any failure."""

    status: str  # "ok", "partial" or "error"
    expiries: list = field(default_factory=list)  # [{date, expiryType, nearPrice, quoteType, timeStamp, pairs}]
    reason: str | None = None
    requests: int = 0


def option_chains(symbol: str, expiries: int, max_dte: int | None, today: dt.date, seconds: float) -> ChainReply:
    """One `expirations` call, then one `chains` call per chosen expiry (the first `expiries` on or after `today`,
    and within `max_dte` days when it is given). Read only. Never raises: a failure is in the reply."""
    got: list[dict] = []
    sent = 0
    try:
        from woden_etrade import api
        from woden_etrade.deadline import Deadline
        from woden_etrade.errors import ETradeError
        from woden_etrade.http import Client

        try:
            with Client(Deadline(max(1.0, seconds))) as client:
                counter = client.session = _Counting(client.session)
                listed = api.expirations(client, etrade_symbol(symbol)).data["expirations"]
                chosen = [e for e in listed if dt.date.fromisoformat(e["date"]) >= today]
                if max_dte is not None:
                    chosen = [e for e in chosen if (dt.date.fromisoformat(e["date"]) - today).days <= max_dte]
                for e in chosen[:expiries]:
                    chain = api.chains(client, etrade_symbol(symbol), dt.date.fromisoformat(e["date"])).data
                    got.append(
                        {
                            "date": e["date"], "expiryType": e.get("expiryType"), "nearPrice": chain.get("nearPrice"),
                            "quoteType": chain.get("quoteType"), "timeStamp": chain.get("timeStamp"),
                            "pairs": chain.get("pairs") or [],
                        }
                    )
                sent = counter.count
        except ETradeError as error:
            return ChainReply("partial" if got else "error", got, error.reason, sent)
        if not chosen:
            return ChainReply("error", [], f"E*TRADE lists no expiry for {symbol} in the range asked", sent)
        return ChainReply("ok", got, None, sent)
    except Exception as error:  # a broken import or an odd reply; the message may hold a path or a key name
        return ChainReply("partial" if got else "error", got, f"E*TRADE chain read failed ({type(error).__name__})", sent)


def etrade_symbol(symbol: str) -> str:
    """The E*TRADE spelling of a symbol. E*TRADE writes a share class with a dot (BRK.B); Yahoo, Finviz and our lists write BRK-B.
    Every E*TRADE call in woden_data goes through this one helper."""
    return str(symbol).strip().upper().replace("-", ".")


@dataclass
class QuotesReply:
    status: str  # "ok" or "error"
    quotes: list = field(default_factory=list)  # E*TRADE quote items as sent
    reason: str | None = None
    requests: int = 0


def _our_names(quotes: list, symbols: list[str]) -> list:
    """Write each reply item under the name the caller asked for (BRK.B comes back as BRK-B when BRK-B was asked)."""
    ours = {etrade_symbol(s): str(s).strip().upper() for s in symbols}
    out = []
    for item in quotes:
        name = ours.get(str(item.get("symbol", "")).upper()) if isinstance(item, dict) else None
        out.append({**item, "symbol": name} if name else item)
    return out


def stock_quotes(symbols: list[str], seconds: float) -> QuotesReply:
    """One `quotes` call for up to 50 symbols. Read only. Never raises: a failure is in the reply."""
    counter = None
    try:
        from woden_etrade import api
        from woden_etrade.deadline import Deadline
        from woden_etrade.errors import ETradeError
        from woden_etrade.http import Client

        try:
            with Client(Deadline(max(1.0, seconds))) as client:
                counter = client.session = _Counting(client.session)
                result = api.quotes(client, [etrade_symbol(s) for s in symbols])
        except ETradeError as error:
            return QuotesReply("error", [], error.reason, counter.count if counter else 0)
        quotes = result.data.get("quotes") if isinstance(result.data, dict) else None
        return QuotesReply("ok", _our_names(quotes or [], symbols), None, counter.count)
    except Exception as error:  # a broken import or an odd reply; the message may hold a path or a key name
        return QuotesReply("error", [], f"E*TRADE quote read failed ({type(error).__name__})", counter.count if counter else 0)
