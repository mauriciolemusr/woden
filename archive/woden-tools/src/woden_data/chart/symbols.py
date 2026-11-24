"""Which symbols the levels file covers: watchlist + held names + hot list (design 2.1, 2.3).

The Woden workspace folder comes from env `WODEN_WORKSPACE` (tests) or the default below.
Each source can be missing: it adds nothing and the reason goes to the warnings.
"""

import json
import os
import re
from pathlib import Path

DEFAULT_WORKSPACE = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/workspace")
SYMBOL = re.compile(r"^[A-Z0-9.^=-]{1,12}$")


def workspace() -> Path:
    return Path(os.environ.get("WODEN_WORKSPACE") or DEFAULT_WORKSPACE)


def read_list(path: Path) -> list[str]:
    """One symbol per line; `#` starts a comment."""
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        word = line.split("#", 1)[0].strip().split()
        if word:
            out.append(word[0].upper())
    return out


def _held(state: dict) -> list[str]:
    out = []
    for kind, key in (("stock", "symbol"), ("options", "underlying")):
        for pos in (state.get(kind) or {}).get("positions") or []:
            name = pos.get(key) or pos.get("symbol")
            if name:
                out.append(str(name).upper())
    return out


def _hot(doc) -> list[str]:
    items = doc.get("symbols") or doc.get("names") or doc.get("hot") or [] if isinstance(doc, dict) else doc
    out = []
    for item in items if isinstance(items, list) else []:
        name = item.get("symbol") if isinstance(item, dict) else item
        if isinstance(name, str):
            out.append(name.upper())
    return out


def default_set() -> tuple[list[str], list[str]]:
    """Return (symbols, warnings): watchlist, held names and hot list, each name once, first seen first."""
    base = workspace()
    warnings, names = [], []
    sources = (
        ("watchlist", base / "watchlist.txt", read_list),
        ("held names", base / "state" / "portfolio_state.json", lambda p: _held(json.loads(p.read_text(encoding="utf-8")))),
        ("hot list", base / "state" / "watch_hot.json", lambda p: _hot(json.loads(p.read_text(encoding="utf-8")))),
    )
    for label, path, reader in sources:
        if not path.exists():
            if label != "hot list":  # the hot list is written by L8: absent until then
                warnings.append(f"{label}: {path.name} not found")
            continue
        try:
            names += reader(path)
        except (OSError, ValueError, AttributeError):
            warnings.append(f"{label}: {path.name} could not be read")
    seen, out = set(), []
    for name in names:
        if SYMBOL.fullmatch(name) and name not in seen:
            seen.add(name)
            out.append(name)
    return out, warnings
