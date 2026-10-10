"""`macro`: VIX, VIX3M, their ratio and regime, and the 2 year and 10 year Treasury yields."""

from .. import output
from ..core import Context, Result
from ..sources import cboe, treasury
from ..sources._util import attempt, raise_if_all_failed, stale_warning

NAME = "macro"
HELP = "VIX, VIX3M, ratio and regime (CBOE); 2y, 10y and spread (US Treasury)."


def add_arguments(parser) -> None:
    pass


def run(args, ctx: Context) -> Result:
    today = ctx.now().astimezone(output.NY).date()
    warnings: list[str] = []
    missing, errors = [], []
    data = {"vix": None, "vix3m": None, "vixRegime": None, "treasury": None}

    for key, url, label in (("vix", cboe.VIX_URL, "VIX"), ("vix3m", cboe.VIX3M_URL, "VIX3M")):
        got, error = attempt(cboe.read, ctx, url, label)
        if error is not None:
            errors.append(error)
            missing.append({"source": cboe.SOURCE, "item": label, "reason": error.reason})
        else:
            data[key] = got
    if data["vix"] and data["vix3m"]:
        data["vixRegime"] = cboe.regime(data["vix"], data["vix3m"], warnings)

    got, error = attempt(treasury.read, ctx, today, warnings)
    if error is not None:
        errors.append(error)
        missing.append({"source": treasury.SOURCE, "item": "treasury", "reason": error.reason})
    else:
        data["treasury"] = got

    raise_if_all_failed(sum(1 for v in ("vix", "vix3m", "treasury") if data[v] is not None), errors)
    for label, block in (("VIX", data["vix"]), ("VIX3M", data["vix3m"]), ("treasury", data["treasury"])):
        if block:
            text = stale_warning(label, block["date"], today)
            if text:
                warnings.append(text)
    for block in (data["vix"], data["vix3m"]):
        if block:
            block.pop("_close", None)
    return Result(data, warnings, missing)
