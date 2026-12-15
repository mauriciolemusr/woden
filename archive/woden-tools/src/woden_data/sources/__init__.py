"""Source registry. `sources.get("bars")` returns the module that supplies daily bars.

A source is a module in this package with `KIND` (for example "bars"), `NAME` (the
selector, for example "yahoo"), `SOURCE` (the label printed in every data block, for
example "yahoo_chart") and a `fetch` function for its kind. To add a source, add one
file here. Select it with env `WODEN_DATA_<KIND>_SOURCE` (or the same key in
`var/woden-data.json`), for example `WODEN_DATA_BARS_SOURCE=massive`. Callers do not change.
"""

import importlib
import pkgutil

from .. import config
from ..errors import ConfigError

DEFAULTS = {"bars": "yahoo"}


def _modules(package: str = __name__):
    pkg = importlib.import_module(package)
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{package}.{info.name}")
        except Exception:  # a broken source file must not break the others
            continue
        if hasattr(module, "KIND") and hasattr(module, "NAME") and hasattr(module, "SOURCE"):
            yield module


def get(kind: str, package: str = __name__):
    """Return the selected source module for `kind`."""
    wanted = config.setting(f"{kind.upper()}_SOURCE") or DEFAULTS.get(kind)
    available = [m for m in _modules(package) if m.KIND == kind]
    for module in available:
        if module.NAME == wanted:
            return module
    names = ", ".join(sorted(m.NAME for m in available)) or "none"
    raise ConfigError(f"no {kind} source named {wanted!r} (available: {names})")
