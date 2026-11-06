"""`macro`: live VIX, VIX9D, VIX3M (Yahoo), their ratios and regime, and the 2 year and 10 year Treasury yields.

Each VIX block has `asOf` and `basis` (`live` or `prior_close`). The CBOE history files are the named backup;
they are always `prior_close`. When the session is open and the value is not live (stale, or only the backup
answered), the command still prints what it has, marks the item missing and exits 10. It never passes an
old value off as live.

`--force-fallback` skips Yahoo and reads the three CBOE files on purpose (a test of the backup path). The values
are `prior_close`, the warnings say "FORCED FALLBACK", and the run does not mark the VIX items missing (the caller asked for it).
"""

from .. import market, output
from ..core import Context, Result
from ..errors import ConfigError, DataError, UsageError
from ..sources import cboe, treasury, vix_live
from ..sources._util import attempt, raise_if_all_failed, stale_warning

NAME = "macro"
HELP = "Live VIX, VIX9D, VIX3M with asOf and basis (Yahoo; backup CBOE history), ratio and regime; 2y, 10y and spread (US Treasury)."

CBOE_URLS = {"vix": (cboe.VIX_URL, "VIX"), "vix9d": (cboe.VIX9D_URL, "VIX9D"), "vix3m": (cboe.VIX3M_URL, "VIX3M")}


def add_arguments(parser) -> None:
    parser.add_argument("--force-fallback", action="store_true",
                        help="skip live Yahoo and read VIX, VIX9D and VIX3M from the CBOE history files (prior close, not live)")


def _backup(ctx: Context, keys, errors: list, missing: list) -> dict:
    out = {}
    for key in keys:
        url, label = CBOE_URLS[key]
        got, error = attempt(cboe.read, ctx, url, label)
        if error is not None:
            errors.append(error)
            missing.append({"source": cboe.SOURCE, "item": label, "reason": error.reason})
        else:
            out[key] = got
    return out


def _primary_vix(ctx: Context, in_session: bool, data: dict, warnings: list, missing: list, errors: list) -> None:
    """Live VIX from Yahoo; on a source failure, the CBOE backup (prior close) and, in an open session, a missing item."""
    try:
        blocks, problems = vix_live.read(ctx, warnings)
        data.update(blocks)
        for text in problems:
            missing.append({"source": vix_live.SOURCE, "item": "VIX", "reason": text})
        if problems:  # a stale quote: the backup cannot be fresher, but show it for the record
            warnings.append("live VIX is stale; the values below are NOT live: " + "; ".join(problems))
    except (ConfigError, UsageError):
        raise
    except DataError as error:
        warnings.append(f"PRIMARY FAILED ({error.reason}); VIX values come from backup source {cboe.SOURCE} (prior close, not live)")
        data.update(_backup(ctx, ("vix", "vix9d", "vix3m"), errors, missing))
        if in_session and any(data[k] for k in ("vix", "vix9d", "vix3m")):
            missing.append({
                "source": cboe.SOURCE, "item": "VIX",
                "reason": f"live VIX is unavailable in an open session ({error.reason}); only prior-close history is available",
            })
        if not any(data[k] for k in ("vix", "vix3m")):
            errors.append(error)


def run(args, ctx: Context) -> Result:
    today = ctx.now().astimezone(output.NY).date()
    in_session = market.is_open(ctx.now())
    warnings: list[str] = []
    missing, errors = [], []
    data = {"vix": None, "vix9d": None, "vix3m": None, "vixRegime": None, "treasury": None}

    if getattr(args, "force_fallback", False):
        warnings.append(f"FORCED FALLBACK: live Yahoo VIX was skipped; VIX, VIX9D and VIX3M come from {cboe.SOURCE} (prior close, not live)")
        data.update(_backup(ctx, ("vix", "vix9d", "vix3m"), errors, missing))
    else:
        _primary_vix(ctx, in_session, data, warnings, missing, errors)

    if data["vix"] and data["vix3m"]:
        data["vixRegime"] = cboe.regime(data["vix"], data["vix3m"], warnings)
        data["vixRegime"]["source"] = data["vix"]["source"]
        data["vixRegime"]["basis"] = "live" if data["vix"]["basis"] == data["vix3m"]["basis"] == "live" else "prior_close"
        if data["vix9d"] and data["vix"]["date"] == data["vix9d"]["date"]:
            data["vixRegime"]["ratio9dVix"] = round(data["vix9d"]["_close"] / data["vix"]["_close"], 2)

    got, error = attempt(treasury.read, ctx, today, warnings)
    if error is not None:
        errors.append(error)
        missing.append({"source": treasury.SOURCE, "item": "treasury", "reason": error.reason})
    else:
        data["treasury"] = got

    raise_if_all_failed(sum(1 for v in ("vix", "vix3m", "treasury") if data[v] is not None), errors)
    for label, key in (("VIX", "vix"), ("VIX9D", "vix9d"), ("VIX3M", "vix3m"), ("treasury", "treasury")):
        block = data[key]
        if block:
            text = stale_warning(label, block["date"], today)
            if text:
                warnings.append(text)
    for key in ("vix", "vix9d", "vix3m"):
        if data[key]:
            data[key].pop("_close", None)
    return Result(data, warnings, missing)
